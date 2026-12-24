-- ============================================================================
-- NAD report — 2 queries to run on the tenant schema
-- for "NAD generation script (Excel input).py"
--
-- 1. Find & REPLACE ALL {TERM_IDS} with your term id(s), e.g.  12   or   12,15,18
--    (it appears 5 times in each query)
-- 2. Run both queries and export each result (with headers) to .xlsx or .csv
-- 3. Save both files in ONE folder as:
--        01_exam_data.xlsx        (Query 1)
--        02_student_details.xlsx  (Query 2)
-- ============================================================================


-- ----------------------------------------------------------------------------
-- Query 1  ->  01_exam_data.xlsx
-- One row per student per course: marks/grades, max/min internal & external
-- marks from the exam schema, internal/external marks scored, SGPA and CGPA.
-- ----------------------------------------------------------------------------
SELECT
    t.name as term_name,
    espe.ukid as student_ukid,
    coalesce(c.course_code,cv.course_code) course_code,
    CAST(
        (
            (CAST(t.acad_year_start AS SIGNED) - CAST(sp.year_of_joining AS SIGNED)) *
            CASE
                WHEN p.system = 'semester' THEN 2
                WHEN p.system = 'trimester' THEN 3
                ELSE 1
            END
        ) + CAST(t.sequence AS SIGNED)
        AS SIGNED
    ) as sem_year_no,
    (CAST(t.acad_year_start AS SIGNED) - CAST(sp.year_of_joining AS SIGNED) + 1) AS year_of_study,
    t.acad_year_start AS acad_year_start,
    t.acad_year_end AS acad_year_end,
    pt.name AS programme_type,
    p.system,
    coalesce(c.course_name,cv.course_name) course_name,
    cv.course_credits  course_credits,
    eesc.marks,
    eesc.re_exam_marks as re_exam_ku_marks,
    CASE WHEN (eesc.is_failed) >= 1 THEN 'FAIL' ELSE 'PASS' END is_failed,
    eesc.grade,
    eesc.re_exam_grade as re_exam_ku_grade,
    eesc.grade_point,
    eesc.re_exam_grade_point as re_exam_ku_grade_point,
    (eesc.grade_point * cv.course_credits) AS credit_points,
    (eesc.re_exam_grade_point * cv.course_credits) AS re_exam_ku_credit_points,
    tc.id AS term_course_id,
    -- max / min marks from the examination schema
    COALESCE(sw.max_internal_marks, 0) AS max_internal_marks,
    COALESCE(sw.max_external_marks, 0) AS max_external_marks,
    COALESCE(sw.min_internal_marks, 0) AS min_internal_marks,
    COALESCE(sw.min_external_marks, 0) AS min_external_marks,
    -- internal / external marks actually scored
    ie.internal_marks,
    ie.external_marks,
    -- latest SGPA / CGPA for this exam
    sg.sgpa,
    cg.cgpa
FROM
    ems_student_programme_enrollment espe
INNER JOIN ems_student_course_enrollment esce
    ON espe.id = esce.student_programme_enrollment_id
INNER JOIN ems_examination ee
    ON ee.id = espe.exam_id
INNER JOIN term_course tc
    ON tc.id = esce.term_course_id
    left join course_version cv on cv.id = tc.course_version_id
    left join course c on c.course_id = cv.course_id
INNER JOIN student_profile sp
    ON sp.ukid = espe.ukid
INNER JOIN programme p
    ON p.programme_id = sp.programme_id
LEFT JOIN programme_types pt
    ON pt.id = p.programme_type_id
INNER JOIN term t
    ON t.id = ee.term_id
INNER JOIN ems_examination_student_course_grade eesc
    ON eesc.term_course_id = tc.id AND eesc.student_ukid = espe.ukid
INNER JOIN ems_examination_course_schema ecs
    ON ecs.examination_id = ee.id AND ecs.course_id = tc.course_id
-- schema weights: max/min internal & external marks per examination schema
LEFT JOIN (
    SELECT
        w.examination_schema_id,
        SUM(CASE WHEN w.label IN ('Internal', 'Internals') THEN w.max_w END) AS max_internal_marks,
        SUM(CASE WHEN w.label IN ('External', 'Externals') THEN w.max_w END) AS max_external_marks,
        SUM(CASE WHEN w.label IN ('Internal', 'Internals') THEN w.min_w END) AS min_internal_marks,
        SUM(CASE WHEN w.label IN ('External', 'Externals') THEN w.min_w END) AS min_external_marks
    FROM (
        SELECT
            eescon.examination_schema_id,
            eect.name AS label,
            SUM((eescon.weightage * maximum_marks) / 100) AS max_w,
            SUM((eescon.weightage * minimum_marks) / 100) AS min_w
        FROM ems_examination_schema_composition eescon
        LEFT JOIN ems_examination_schema_component eescot ON eescon.schema_component_id = eescot.id
        LEFT JOIN ems_examination_component_type eect ON eect.id = eescot.component_type_id
        WHERE eescon.examination_schema_id IN (
            SELECT DISTINCT ecs2.examination_schema_id
            FROM ems_examination_course_schema ecs2
            INNER JOIN ems_examination ee2 ON ee2.id = ecs2.examination_id
            WHERE ee2.term_id IN ({TERM_IDS})
        )
        GROUP BY eescon.examination_schema_id, eect.name
    ) w
    GROUP BY w.examination_schema_id
) sw ON sw.examination_schema_id = ecs.examination_schema_id
-- internal / external component marks scored per student per course
LEFT JOIN (
    SELECT
        eesm.student_ukid,
        eesm.term_course_id,
        SUM(CASE WHEN eect.name = 'Internal' THEN eesm.marks END) AS internal_marks,
        SUM(CASE WHEN eect.name = 'External' THEN eesm.marks END) AS external_marks
    FROM ems_examination_student_marks eesm
    INNER JOIN ems_examination_schema_composition eescon ON eescon.id = eesm.exam_schema_composition_id
    INNER JOIN ems_examination_schema_component eescot ON eescot.id = eescon.schema_component_id
    INNER JOIN ems_examination_component_type eect ON eect.id = eescot.component_type_id
    INNER JOIN term_course tc2 ON tc2.id = eesm.term_course_id
    WHERE tc2.term_id IN ({TERM_IDS})
        AND eect.name IN ('Internal', 'External')
    GROUP BY eesm.student_ukid, eesm.term_course_id
) ie ON ie.student_ukid = espe.ukid AND ie.term_course_id = tc.id
-- latest SGPA row per (exam, student)
LEFT JOIN (
    SELECT exam_id, student_ukid, COALESCE(re_exam_sgpa, sgpa) AS sgpa,
           ROW_NUMBER() OVER (PARTITION BY exam_id, student_ukid ORDER BY id DESC) AS rn
    FROM ems_examination_student_sgpa
    WHERE exam_id IN (SELECT id FROM ems_examination WHERE term_id IN ({TERM_IDS}))
) sg ON sg.exam_id = espe.exam_id AND sg.student_ukid = espe.ukid AND sg.rn = 1
-- latest CGPA row per (exam, student)
LEFT JOIN (
    SELECT exam_id, student_ukid, COALESCE(re_exam_cgpa, cgpa) AS cgpa,
           ROW_NUMBER() OVER (PARTITION BY exam_id, student_ukid ORDER BY id DESC) AS rn
    FROM ems_examination_student_cgpa
    WHERE exam_id IN (SELECT id FROM ems_examination WHERE term_id IN ({TERM_IDS}))
) cg ON cg.exam_id = espe.exam_id AND cg.student_ukid = espe.ukid AND cg.rn = 1
WHERE
    t.id IN ({TERM_IDS})
    AND esce.enrollment_status != 'NOT_ENROLLED'
GROUP BY eesc.student_ukid, tc.course_name, t.name, tc.id;


-- ----------------------------------------------------------------------------
-- Query 2  ->  02_student_details.xlsx
-- One row per student: name, programme, college, parents, roll no, ABC id,
-- DOB, caste/religion, specialisations, blood group, PH.
--
-- Blood group / PH field IDs are tenant-specific — edit them in ONE place,
-- the "ids" line near the bottom:
--     KU / Kishkinda University : 44 AS blood_id, 149 AS ph_id
--     all other tenants         : 82 AS blood_id, 182 AS ph_id   (default)
-- ----------------------------------------------------------------------------
SELECT
    ua.ukid,
    c.college_name as ORG_NAME,
    c.address as ORG_ADDRESS,
    c.city AS ORG_CITY,
    c.state_name AS ORG_STATE,
    c.pincode AS ORG_PIN,
    p.programme_name AS COURSE_NAME,
    sp.year_of_joining AS ADMISSION_YEAR,
    d.department_name AS DEPARTMENT,
    ua.registration_id AS REGN_NO,
    sp.application_number AS APPLICATION_NUMBER,
    CONCAT_WS(' ', ua.f_name, ua.m_name, ua.l_name) AS CNAME,
    CASE
        WHEN sp.gender = 'male' THEN 'M'
        WHEN sp.gender = 'Female' THEN 'F'
        WHEN sp.gender = 'Transgender' THEN 'T'
        WHEN sp.gender = ' Not Available' THEN 'X'
    END AS GENDER,
    a.phone AS MOBILE,
    a.EMAIL,
    null AS ORG_CODE,
    null AS ORG_NAME_L,
    p.programme_code AS ACADEMIC_COURSE_ID,
    null AS COURSE_NAME_L,
    null AS COURSE_SUBTITLE,
    null AS INTR_COURSE_NAME_FIRST,
    null AS INTR_COURSE_NAME_SECOND,
    null AS STREAM_L,
    null AS STREAM_SECOND_L,
    null AS PHOTO,
    'O' AS MRKS_REC_STATUS,
    -- master fields
    um.mother_name, um.mother_first_name, um.mother_middle_name, um.mother_last_name,
    um.father_name, um.father_first_name, um.father_middle_name, um.father_last_name,
    um.guardian_name, um.guardian_first_name, um.guardian_middle_name, um.guardian_last_name,
    um.university_roll_number, um.aadhar_name, um.dob, um.abc_id,
    um.C, um.Re, um.Nat, um.pt,
    -- specialisations
    spc.major, spc.specialisation, spc.concentration, spc.honour, spc.minor,
    -- blood group / PH
    bp.blood_group_value, bp.ph_value
FROM
    user_attributes ua
INNER JOIN authenticator a ON a.ukid = ua.ukid
INNER JOIN student_profile sp ON sp.ukid = ua.ukid
INNER JOIN programme p ON p.programme_id = sp.programme_id
INNER JOIN department d ON d.department_id = p.department_id
INNER JOIN college c ON c.college_id = d.college_id
LEFT JOIN (
    SELECT
        t1.ukid,
        MAX(CASE WHEN t2.identifier = 'MOTHER_NAME' THEN t1.value END) AS mother_name,
        MAX(CASE WHEN t2.identifier = 'MOTHER_FIRST_NAME' THEN t1.value END) AS mother_first_name,
        MAX(CASE WHEN t2.identifier = 'MOTHER_MIDDLE_NAME' THEN t1.value END) AS mother_middle_name,
        MAX(CASE WHEN t2.identifier = 'MOTHER_LAST_NAME' THEN t1.value END) AS mother_last_name,
        MAX(CASE WHEN t2.identifier = 'FATHER_NAME' THEN t1.value END) AS father_name,
        MAX(CASE WHEN t2.identifier = 'FATHER_FIRST_NAME' THEN t1.value END) AS father_first_name,
        MAX(CASE WHEN t2.identifier = 'FATHER_MIDDLE_NAME' THEN t1.value END) AS father_middle_name,
        MAX(CASE WHEN t2.identifier = 'FATHER_LAST_NAME' THEN t1.value END) AS father_last_name,
        MAX(CASE WHEN t2.identifier = 'GUARDIAN_NAME' THEN t1.value END) AS guardian_name,
        MAX(CASE WHEN t2.identifier = 'GUARDIAN_FIRST_NAME' THEN t1.value END) AS guardian_first_name,
        MAX(CASE WHEN t2.identifier = 'GUARDIAN_MIDDLE_NAME' THEN t1.value END) AS guardian_middle_name,
        MAX(CASE WHEN t2.identifier = 'GUARDIAN_LAST_NAME' THEN t1.value END) AS guardian_last_name,
        MAX(CASE WHEN t2.identifier = 'UNIVERSITY_ROLL_NUMBER' THEN t1.value END) AS university_roll_number,
        MAX(CASE WHEN t2.identifier = 'CERTIFICATE_NAME' THEN t1.value END) AS aadhar_name,
        MAX(CASE WHEN t2.identifier = 'DATE_OF_BIRTH' THEN t1.value END) AS dob,
        MAX(CASE WHEN t2.identifier = 'ACADEMIC_BANK_OF_CREDIT_ID' THEN t1.value END) AS abc_id,
        MAX(CASE WHEN t2.identifier = 'CASTE' THEN t1.value END) AS C,
        MAX(CASE WHEN t2.identifier = 'RELIGION' THEN t1.value END) AS Re,
        MAX(CASE WHEN t2.identifier = 'NATIONALITY' THEN t1.value END) AS Nat,
        MAX(CASE WHEN t2.identifier = 'PERMANENT_ADDRESS' THEN t1.value END) AS pt
    FROM user_details_master_field_value t1
    INNER JOIN user_details_master_field t2 ON t1.field_id = t2.id
    WHERE t2.identifier IN (
            'FATHER_NAME', 'FATHER_FIRST_NAME', 'FATHER_MIDDLE_NAME', 'FATHER_LAST_NAME',
            'GUARDIAN_NAME', 'GUARDIAN_FIRST_NAME', 'GUARDIAN_MIDDLE_NAME', 'GUARDIAN_LAST_NAME',
            'MOTHER_NAME', 'MOTHER_FIRST_NAME', 'MOTHER_MIDDLE_NAME', 'MOTHER_LAST_NAME',
            'UNIVERSITY_ROLL_NUMBER', 'CERTIFICATE_NAME', 'DATE_OF_BIRTH', 'ACADEMIC_BANK_OF_CREDIT_ID',
            'CASTE', 'RELIGION', 'NATIONALITY', 'PERMANENT_ADDRESS'
        )
        AND t1.ukid IN (
            SELECT espe.ukid FROM ems_student_programme_enrollment espe
            INNER JOIN ems_examination ee ON ee.id = espe.exam_id
            WHERE ee.term_id IN ({TERM_IDS})
        )
    GROUP BY t1.ukid
) um ON um.ukid = ua.ukid
LEFT JOIN (
    SELECT
        pss.ukid,
        MAX(CASE WHEN psm.specialisation_type = 'MAJOR' THEN s.name END) AS major,
        MAX(CASE WHEN psm.specialisation_type = 'SPECIALISATION' THEN s.name END) AS specialisation,
        MAX(CASE WHEN psm.specialisation_type = 'CONCENTRATION' THEN s.name END) AS concentration,
        MAX(CASE WHEN psm.specialisation_type = 'HONOUR' THEN s.name END) AS honour,
        MAX(CASE WHEN psm.specialisation_type = 'MINOR' THEN s.name END) AS minor
    FROM programme_specialisation_student pss
    INNER JOIN programme_specialisation_mapping psm ON psm.id = pss.programme_specialisation_mapping_id
    LEFT JOIN specialisation s ON psm.specialisation_id = s.id
    WHERE psm.is_deleted = 0
        AND (s.is_deleted = 0 OR s.is_deleted IS NULL)
        AND pss.ukid IN (
            SELECT espe.ukid FROM ems_student_programme_enrollment espe
            INNER JOIN ems_examination ee ON ee.id = espe.exam_id
            WHERE ee.term_id IN ({TERM_IDS})
        )
    GROUP BY pss.ukid
) spc ON spc.ukid = ua.ukid
LEFT JOIN (
    SELECT
        v.ukid,
        MAX(CASE WHEN v.field_id = ids.blood_id THEN COALESCE(li.name, v.value) END) AS blood_group_value,
        MAX(CASE WHEN v.field_id = ids.ph_id THEN COALESCE(li.name, v.value) END) AS ph_value
    FROM user_details_master_field_value v
    INNER JOIN (SELECT 82 AS blood_id, 182 AS ph_id) ids    -- <== tenant-specific field IDs
        ON v.field_id IN (ids.blood_id, ids.ph_id)
    LEFT JOIN user_details_master_field_list_item li
        ON CAST(li.id AS CHAR) COLLATE utf8mb4_unicode_ci = v.value AND li.field_id = v.field_id
    WHERE v.value IS NOT NULL
        AND v.ukid IN (
            SELECT espe.ukid FROM ems_student_programme_enrollment espe
            INNER JOIN ems_examination ee ON ee.id = espe.exam_id
            WHERE ee.term_id IN ({TERM_IDS})
        )
    GROUP BY v.ukid
) bp ON bp.ukid = ua.ukid
WHERE ua.ukid IN (
    SELECT espe.ukid FROM ems_student_programme_enrollment espe
    INNER JOIN ems_examination ee ON ee.id = espe.exam_id
    WHERE ee.term_id IN ({TERM_IDS})
);
