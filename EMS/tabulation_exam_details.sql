-- ============================================================================
-- Tabulation Report (TR) — EXAM DETAILS query.
-- Run this on the tenant schema (e.g. in Superset SQL Lab), export the result
-- as CSV, and set EXAM_DETAILS_CSV in tabulation_report_v2.py to its path.
-- Student details come from tabulation_user_details.sql (USER_DETAILS_CSV);
-- use the same term / programme ids in both.
--
-- BEFORE RUNNING, edit the marked values:
--   TERM IDS      -> 4 places, e.g.  IN (101, 102)
--   PROGRAMME IDS -> 2 places; leave the  1 = 1  line as is for all programmes,
--                    or replace it with  sp.programme_id IN (12, 13)
--
-- One row per (student, term course, examination): REGULAR attempts for courses
-- of the requested term(s), plus every BACKLOG attempt by those students.
-- Written without CTEs/window functions so it also runs on MySQL 5.7.
-- ============================================================================
SELECT
    eesc.student_ukid,
    esce.type AS enrollment_type,
    COALESCE(c.course_code, cv.course_code) AS course_code,
    COALESCE(c.course_name, cv.course_name) AS course_name,
    cv.course_credits AS course_credits,
    eesc.term_course_id,
    eesc.examination_id,
    t.name AS term_name,
    t.acad_year_start AS term_start_year,
    t.sequence AS term_sequence,
    ee.name AS examination_name,
    eesc.marks AS total,
    COALESCE(eesc.moderation_grade, eesc.grade) AS grade,
    COALESCE(eesc.moderation_grade_point, eesc.grade_point) AS grade_point,
    -- prefer the grade row's split, fall back to the summed component marks
    COALESCE(eesc.internal_marks, comp.internal_marks_comp) AS internal_marks,
    COALESCE(eesc.external_marks, comp.external_marks_comp) AS external_marks,
    comp.internal_moderation_marks,
    comp.external_moderation_marks,
    comp.internal_revaluation_marks,
    comp.external_revaluation_marks,
    eesc.moderation_marks AS final_exam_moderation_marks,
    IF((eesc.is_failed + eesc.is_failed_for_re_exam) >= 1, 'fail', 'pass') AS is_failed,
    IF((eesc.is_failed + eesc.is_failed_for_re_exam) >= 1, 0, cv.course_credits) AS earned_credit,
    IF((eesc.is_failed + eesc.is_failed_for_re_exam) >= 1, 0,
       cv.course_credits * COALESCE(eesc.moderation_grade_point, eesc.grade_point)) AS unit_point,
    g.cgpa,
    g.sgpa
FROM ems_examination_student_course_grade eesc
JOIN ems_examination ee ON ee.id = eesc.examination_id
JOIN term t ON t.id = ee.term_id
JOIN ems_student_programme_enrollment espe
    ON espe.exam_id = eesc.examination_id AND espe.ukid = eesc.student_ukid
JOIN ems_student_course_enrollment esce
    ON esce.student_programme_enrollment_id = espe.id
   AND esce.term_course_id = eesc.term_course_id
JOIN term_course tc ON tc.id = eesc.term_course_id
LEFT JOIN course_version cv ON cv.id = tc.course_version_id
LEFT JOIN course c ON c.course_id = cv.course_id

-- students with a REGULAR enrollment in the requested term(s) / programme(s)
LEFT JOIN (
    SELECT DISTINCT espe2.ukid
    FROM ems_student_programme_enrollment espe2
    JOIN ems_student_course_enrollment esce2 ON esce2.student_programme_enrollment_id = espe2.id
    JOIN term_course tc2 ON tc2.id = esce2.term_course_id
    LEFT JOIN student_profile sp ON sp.ukid = espe2.ukid
    WHERE esce2.type = 'REGULAR'
      AND tc2.term_id IN (101)          -- <== TERM IDS (1 of 4)
      AND 1 = 1                         -- <== PROGRAMME IDS (1 of 2): sp.programme_id IN (...)
) rs ON rs.ukid = eesc.student_ukid

-- subject-wise Internal/External marks, moderation and revaluation from components.
-- A component type counts as External if its name looks like an end/external/re-exam
-- component, otherwise Internal. Edit the CASE if the split is wrong for a tenant.
LEFT JOIN (
    SELECT x.student_ukid, x.term_course_id,
           SUM(CASE WHEN x.bucket = 'Internal' THEN x.marks END)             AS internal_marks_comp,
           SUM(CASE WHEN x.bucket = 'External' THEN x.marks END)             AS external_marks_comp,
           SUM(CASE WHEN x.bucket = 'Internal' THEN x.moderation_marks END)  AS internal_moderation_marks,
           SUM(CASE WHEN x.bucket = 'External' THEN x.moderation_marks END)  AS external_moderation_marks,
           SUM(CASE WHEN x.bucket = 'Internal' THEN x.revaluation_marks END) AS internal_revaluation_marks,
           SUM(CASE WHEN x.bucket = 'External' THEN x.revaluation_marks END) AS external_revaluation_marks
    FROM (
        SELECT eesm.student_ukid, eesm.term_course_id,
               eesm.marks, eesm.moderation_marks, eesm.revaluation_marks,
               CASE WHEN LOWER(eect.name) LIKE '%external%'
                      OR LOWER(eect.name) LIKE '%end-term%'
                      OR LOWER(eect.name) LIKE '%end term%'
                      OR LOWER(eect.name) = 're-exam'
                    THEN 'External' ELSE 'Internal' END AS bucket
        FROM ems_examination_student_marks eesm
        JOIN ems_examination_schema_composition eescon ON eescon.id = eesm.exam_schema_composition_id
        JOIN ems_examination_schema_component eescot ON eescot.id = eescon.schema_component_id
        JOIN ems_examination_component_type eect ON eect.id = eescot.component_type_id
        JOIN (
            SELECT DISTINCT espe3.ukid
            FROM ems_student_programme_enrollment espe3
            JOIN ems_student_course_enrollment esce3 ON esce3.student_programme_enrollment_id = espe3.id
            JOIN term_course tc3 ON tc3.id = esce3.term_course_id
            LEFT JOIN student_profile sp ON sp.ukid = espe3.ukid
            WHERE esce3.type = 'REGULAR'
              AND tc3.term_id IN (101)  -- <== TERM IDS (2 of 4)
              AND 1 = 1                 -- <== PROGRAMME IDS (2 of 2): sp.programme_id IN (...)
        ) rs3 ON rs3.ukid = eesm.student_ukid
    ) x
    GROUP BY x.student_ukid, x.term_course_id
) comp ON comp.student_ukid = eesc.student_ukid AND comp.term_course_id = eesc.term_course_id

-- latest CGPA / SGPA per student across the requested term(s)' examinations
LEFT JOIN (
    SELECT cg.student_ukid,
           COALESCE(cg.re_exam_cgpa, cg.cgpa) AS cgpa,
           COALESCE(sg.re_exam_sgpa, sg.sgpa) AS sgpa
    FROM ems_examination_student_cgpa cg
    JOIN (
        SELECT student_ukid, MAX(exam_id) AS exam_id
        FROM ems_examination_student_cgpa
        WHERE exam_id IN (SELECT id FROM ems_examination
                          WHERE term_id IN (101))   -- <== TERM IDS (3 of 4)
        GROUP BY student_ukid
    ) lc ON lc.student_ukid = cg.student_ukid AND lc.exam_id = cg.exam_id
    LEFT JOIN ems_examination_student_sgpa sg
        ON sg.exam_id = cg.exam_id AND sg.student_ukid = cg.student_ukid
) g ON g.student_ukid = eesc.student_ukid

WHERE rs.ukid IS NOT NULL
  AND (
        (esce.type = 'REGULAR' AND tc.term_id IN (101))  -- <== TERM IDS (4 of 4)
     OR esce.type = 'BACKLOG'
  )
ORDER BY eesc.student_ukid, course_code, t.acad_year_start, t.sequence;
