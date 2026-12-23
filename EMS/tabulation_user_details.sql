-- ============================================================================
-- Tabulation Report (TR) — USER DETAILS query.
-- Run this on the tenant schema (e.g. in Superset SQL Lab), export the result
-- as CSV, and set USER_DETAILS_CSV in tabulation_report_v2.py to its path.
--
-- BEFORE RUNNING, edit the marked values (use the same ids as in
-- tabulation_exam_details.sql):
--   TERM IDS      -> e.g.  IN (101, 102)
--   PROGRAMME IDS -> leave  1 = 1  for all programmes, or replace it with
--                    sp2.programme_id IN (12, 13)
--
-- One row per student with a REGULAR enrollment in the requested term(s).
-- ============================================================================
SELECT
    ua.ukid AS ukid,
    COALESCE(ua.registration_id, sp.application_number) AS registration_id,
    sp.application_number AS application_number,
    sp.year_of_joining AS year_of_joining,
    p.programme_name AS programme_name,
    d.department_name AS department_name,
    NULL AS father_name,
    NULL AS mother_name,
    TRIM(CONCAT_WS(' ', ua.f_name, ua.m_name, ua.l_name)) AS student_name,
    NULL AS current_semester,
    NULL AS current_year,
    sp.gender AS gender
FROM user_attributes ua
JOIN (
    SELECT DISTINCT espe.ukid
    FROM ems_student_programme_enrollment espe
    JOIN ems_student_course_enrollment esce ON esce.student_programme_enrollment_id = espe.id
    JOIN term_course tc ON tc.id = esce.term_course_id
    LEFT JOIN student_profile sp2 ON sp2.ukid = espe.ukid
    WHERE esce.type = 'REGULAR'
      AND tc.term_id IN (101)           -- <== TERM IDS
      AND 1 = 1                         -- <== PROGRAMME IDS: sp2.programme_id IN (...)
) rs ON rs.ukid = ua.ukid
LEFT JOIN student_profile sp ON sp.ukid = ua.ukid
LEFT JOIN programme p ON p.programme_id = sp.programme_id
LEFT JOIN department d ON d.department_id = p.department_id
ORDER BY ua.ukid;
