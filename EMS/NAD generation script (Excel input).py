"""NAD report generator — FILE INPUT version (no database connection).

Same output as "NAD generation script.py", but instead of querying the tenant DB
it reads the results of two queries from Excel / CSV files.

How to use
----------
1. Open "NAD generation queries.sql" (same folder), Replace All {TERM_IDS} with
   your term id(s) (e.g. 12 or 12,15,18) and run both queries on the tenant schema.
   (For KU, change the blood group / PH field IDs in Query 2 — see its comment.)
2. Export each result to Excel (.xlsx) or CSV with the column headers as returned
   (any file names / locations).
3. Set EXAM_DATA_PATH (Query 1) and STUDENT_DETAILS_PATH (Query 2) under
   "INPUT FILES" below, then run this script.
"""

import pandas as pd
import numpy as np
from num2words import num2words
import re
import logging
import warnings
from pathlib import Path

warnings.filterwarnings('ignore')

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# ============================================================================
# INPUT FILES
# ============================================================================

# Set these to the exported query results (.xlsx / .xls / .csv) before running.
EXAM_DATA_PATH = r"C:\Users\suraj\Downloads\30.csv"        # Query 1 — one row per student per course
STUDENT_DETAILS_PATH = r"C:\Users\suraj\Downloads\sqllab_untitled_query_1_20261225T025744.csv"  # Query 2 — one row per student

EXAM_FILE = 'exam data (Query 1)'
STUDENT_FILE = 'student details (Query 2)'

# Identifier columns that must compare equal across files (123 vs '123' vs 123.0).
ID_TEXT_COLS = {'student_ukid', 'ukid'}
ID_INT_COLS = {'term_course_id'}
# Read as text so long numbers (ABC id, phone) don't turn into floats.
FORCE_STR_COLS = ['student_ukid', 'ukid', 'abc_id', 'MOBILE', 'REGN_NO',
                  'APPLICATION_NUMBER', 'university_roll_number', 'ACADEMIC_COURSE_ID', 'ORG_PIN']

EXAM_REQUIRED_COLS = ['term_name', 'student_ukid', 'course_code', 'sem_year_no', 'course_name',
                      'marks', 'term_course_id', 'max_internal_marks', 'max_external_marks',
                      'min_internal_marks', 'min_external_marks']


def _clean_id(val):
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return np.nan
    s = str(val).strip()
    if s == '' or s.upper() in ('NULL', 'NAN', 'NONE'):
        return np.nan
    if re.fullmatch(r'-?\d+\.0+', s):
        s = s.split('.')[0]
    return s


def read_query_file(path):
    """Read one exported query result (xlsx/xls/csv) into a DataFrame."""
    dtype = {c: str for c in FORCE_STR_COLS}
    if path.suffix.lower() in ('.xlsx', '.xls'):
        df = pd.read_excel(path, dtype=dtype)
    else:
        df = pd.read_csv(path, dtype=dtype, encoding='utf-8-sig')
    df.columns = [str(c).strip() for c in df.columns]

    # DB clients often export NULL as the literal text 'NULL'
    df = df.replace({'NULL': np.nan, 'null': np.nan})

    for col in df.columns:
        if col in ID_TEXT_COLS or col in FORCE_STR_COLS:
            df[col] = df[col].map(_clean_id)
        elif col in ID_INT_COLS:
            df[col] = pd.to_numeric(df[col], errors='coerce').astype('Int64')
    return df


def load_inputs(exam_path, student_path):
    """Load the two query-result files. Returns (df_exam, df_students)."""
    out = []
    for label, raw in ((EXAM_FILE, exam_path), (STUDENT_FILE, student_path)):
        raw = str(raw).strip().strip('"')
        if not raw:
            raise ValueError(f"Path for {label} is empty — set it at the top of the script.")
        p = Path(raw)
        if not p.is_file():
            raise FileNotFoundError(f"{label} file not found: {p}")
        if p.suffix.lower() not in ('.xlsx', '.xls', '.csv'):
            raise ValueError(f"{label} must be .xlsx, .xls or .csv: {p}")
        df = read_query_file(p)
        logger.info(f"  {p.name}: {len(df)} rows")
        out.append(df)
    return tuple(out)


def _require_cols(df, cols, name):
    missing = [c for c in cols if c not in df.columns]
    if missing:
        raise ValueError(f"{name} is missing column(s): {', '.join(missing)}. "
                         f"Found: {', '.join(df.columns)}")


# ============================================================================
# DATA PREP (same logic as the DB version's fetch_* functions, on DataFrames)
# ============================================================================

def prepare_exam_data(df_exam, is_re_exam=False):
    """Split Query 1 into (exam rows, subjectwise internal/external marks) and apply
    the same max/min and re-exam handling as the DB version's fetch_exam_data()."""
    _require_cols(df_exam, EXAM_REQUIRED_COLS, EXAM_FILE)
    df_exam = df_exam.copy()
    logger.info(f"Exam records: {len(df_exam)}")

    for c in ('max_internal_marks', 'max_external_marks', 'min_internal_marks', 'min_external_marks',
              'marks', 'grade_point', 'credit_points', 'course_credits', 'sgpa', 'cgpa',
              'internal_marks', 'external_marks'):
        if c in df_exam.columns:
            df_exam[c] = pd.to_numeric(df_exam[c], errors='coerce')

    # Subjectwise internal / external marks scored -> separate frame for create_course_records
    for c in ('internal_marks', 'external_marks'):
        if c not in df_exam.columns:
            df_exam[c] = np.nan
    df_int_ext = (df_exam[['student_ukid', 'term_course_id', 'internal_marks', 'external_marks']]
                  .rename(columns={'internal_marks': 'Internal', 'external_marks': 'External'})
                  .drop_duplicates(subset=['student_ukid', 'term_course_id']))
    df_exam = df_exam.drop(columns=['internal_marks', 'external_marks'])

    for c in ('sgpa', 'cgpa'):
        if c not in df_exam.columns:
            df_exam[c] = None

    df_exam['maximum_marks'] = df_exam['max_internal_marks'].fillna(0) + df_exam['max_external_marks'].fillna(0)
    df_exam['minimum_marks'] = df_exam['min_external_marks'].fillna(0) + df_exam['min_internal_marks'].fillna(0)

    if is_re_exam:
        if 're_exam_ku_marks' in df_exam.columns:
            df_exam['marks'] = pd.to_numeric(df_exam['re_exam_ku_marks'], errors='coerce').fillna(df_exam['marks'])
            df_exam['grade'] = df_exam.get('re_exam_ku_grade', df_exam['grade'])
            df_exam['grade_point'] = df_exam.get('re_exam_ku_grade_point', df_exam['grade_point'])
            df_exam['credit_points'] = df_exam.get('re_exam_ku_credit_points', df_exam['credit_points'])
            df_exam = df_exam[df_exam['re_exam_ku_marks'].notna()]
        else:
            logger.warning(f"Re-exam mode selected but no re-exam columns found in {EXAM_FILE}")

    df_exam = df_exam.drop(columns=[
        're_exam_ku_marks', 're_exam_ku_grade', 're_exam_ku_grade_point', 're_exam_ku_credit_points'
    ], errors='ignore')
    return df_exam, df_int_ext


def prepare_user_details(df_students, student_ukids):
    """Equivalent of fetch_user_details(), from the single Query 2 result."""
    _require_cols(df_students, ['ukid'], STUDENT_FILE)
    df = df_students[df_students['ukid'].isin(set(student_ukids))].drop_duplicates(subset='ukid').copy()
    logger.info(f"Student detail records: {len(df)}")

    raw_cols = ['mother_name', 'mother_first_name', 'mother_middle_name', 'mother_last_name',
                'father_name', 'father_first_name', 'father_middle_name', 'father_last_name',
                'guardian_name', 'guardian_first_name', 'guardian_middle_name', 'guardian_last_name',
                'university_roll_number', 'aadhar_name', 'dob', 'abc_id', 'C', 'Re', 'Nat', 'pt',
                'major', 'specialisation', 'concentration', 'honour', 'minor',
                'blood_group_value', 'ph_value']
    for c in raw_cols:
        if c not in df.columns:
            df[c] = np.nan

    def _join_name(row, prefix):
        full = row[f'{prefix}_name']
        if pd.notna(full):
            return full
        parts = [row.get(f'{prefix}_first_name'), row.get(f'{prefix}_middle_name'),
                 row.get(f'{prefix}_last_name')]
        return ' '.join(str(p) for p in parts if pd.notna(p) and str(p).strip())

    df['RROLL'] = df['university_roll_number']
    df['ABC_ACCOUNT_ID'] = df['abc_id']
    df['AADHAAR_NAME'] = df['aadhar_name']
    df['DOB'] = pd.to_datetime(df['dob'], errors='coerce').dt.strftime('%d/%m/%Y')
    df['CASTE'] = df['C']
    df['RELIGION'] = df['Re']
    df['NATIONALITY'] = df['Nat']
    df['FNAME'] = df.apply(lambda r: _join_name(r, 'father'), axis=1)
    df['MNAME'] = df.apply(lambda r: _join_name(r, 'mother'), axis=1)
    df['GNAME'] = df.apply(lambda r: _join_name(r, 'guardian'), axis=1)
    df['STUDENT_ADDRESS'] = df['pt']

    # Primary specialisation = first available among MAJOR / SPECIALISATION /
    # CONCENTRATION / HONOUR; Minor is the secondary.
    df['SPECIALIZATION_MAJOR'] = (df['major'].fillna(df['specialisation'])
                                  .fillna(df['concentration']).fillna(df['honour']))
    df['SPECIALIZATION_MINOR'] = df['minor']
    df['STREAM'] = df['SPECIALIZATION_MAJOR']
    df['STREAM_SECOND'] = df['SPECIALIZATION_MINOR']

    df['BLOOD_GROUP'] = df['blood_group_value']
    df['PH'] = df['ph_value'].apply(lambda x: 'Y' if x == 'Yes' else 'N' if x == 'No' else None)

    # Drop the raw source columns so they don't leak into the report
    df = df.drop(columns=raw_cols)
    df.rename(columns={"ukid": "student_ukid"}, inplace=True)
    return df


# ============================================================================
# DATA PROCESSING FUNCTIONS
# ============================================================================

def merge_exam_data_with_schema(df_exam, df_cgpa, df_sgpa):
    """Merge exam data with CGPA and SGPA"""
    logger.info("Merging exam data with CGPA and SGPA...")
    
    # Merge CGPA and SGPA on student_ukid
    if not df_cgpa.empty:
        df_cgpa_unique = df_cgpa.groupby('student_ukid').first().reset_index()
        df_exam = df_exam.merge(df_cgpa_unique[['student_ukid', 'cgpa']], on='student_ukid', how='left')
    else:
        df_exam['cgpa'] = None
    
    if not df_sgpa.empty:
        df_sgpa_unique = df_sgpa.groupby('student_ukid').first().reset_index()
        df_exam = df_exam.merge(df_sgpa_unique[['student_ukid', 'sgpa']], on='student_ukid', how='left')
    else:
        df_exam['sgpa'] = None
    
    return df_exam

def process_course_data(df_exam):
    """Process course data - max/min marks are already in the query"""
    logger.info("Processing course data...")
    
    # Max/min marks are included in the query, just ensure they exist
    if 'maximum_marks' not in df_exam.columns:
        df_exam['maximum_marks'] = 0
    if 'minimum_marks' not in df_exam.columns:
        df_exam['minimum_marks'] = 0
    
    return df_exam

def classify_programme_type(programme_type):
    """Bucket a raw programme_type name into 'UG', 'PG', 'PHD', 'DIPLOMA',
    'CERTIFICATE' (or None if unknown).

    'diploma'/'certificate' are checked before pg/ug so a name like 'PG Diploma'
    is treated as a Diploma (UG-level by year), per client instruction.
    """
    if programme_type is None or (isinstance(programme_type, float) and pd.isna(programme_type)):
        return None
    p = str(programme_type).strip().lower()
    if not p:
        return None
    if 'phd' in p or 'ph.d' in p or 'doctora' in p:
        return 'PHD'
    if 'diploma' in p:
        return 'DIPLOMA'
    if 'certificate' in p or 'certification' in p:
        return 'CERTIFICATE'
    if p.startswith('pg') or 'post' in p or 'master' in p:
        return 'PG'
    if p.startswith('ug') or 'under' in p or 'bachelor' in p:
        return 'UG'
    return None


def compute_ncrf_level(programme_type, year_of_study):
    """Derive the NCrF level from programme type and the student's year of study.

    Mapping (per client-shared NCrF Table 3):
        UG / Diploma  1st/2nd/3rd/4th yr -> 4.5 / 5.0 / 5.5 / 6.0
        Certificate   (any year)         -> 4.5  (UG-Certificate)
        PG            1st/2nd yr         -> 6.5 / 7.0
        PhD           (any year)         -> 8.0
    Year of study is computed elsewhere as (acad_year_start - year_of_joining + 1),
    so a 2023 batch is in year 1 during AY 2023-24, year 2 in 2024-25, etc.
    """
    cat = classify_programme_type(programme_type)
    if cat is None:
        return None

    # Levels independent of year of study
    if cat == 'PHD':
        return 8.0
    if cat == 'CERTIFICATE':
        return 4.5

    if year_of_study is None or pd.isna(year_of_study):
        return None
    try:
        y = int(year_of_study)
    except (ValueError, TypeError):
        return None
    if y < 1:
        y = 1

    if cat in ('UG', 'DIPLOMA'):
        # 4th year (Honours / Research) and beyond cap at 6.0
        return {1: 4.5, 2: 5.0, 3: 5.5}.get(y, 6.0)
    if cat == 'PG':
        # 2nd year and beyond cap at 7.0
        return {1: 6.5}.get(y, 7.0)
    return None


def create_course_records(df_exam, df_int_ext=None):
    """Create course records in NAD format"""
    logger.info("Creating course records in NAD format...")

    df = df_exam.copy()

    # Bring in subjectwise Internal / External marks (per student, per term_course).
    if df_int_ext is not None and not df_int_ext.empty and 'term_course_id' in df.columns:
        df = df.merge(df_int_ext, on=['student_ukid', 'term_course_id'], how='left')
    else:
        df['Internal'] = np.nan
        df['External'] = np.nan

    df.sort_values(by=["student_ukid", "term_name", "sem_year_no", "course_code"], inplace=True)
    
    records = []
    max_courses = 0
    grouped = df.groupby(["student_ukid", "term_name", "sem_year_no"])
    
    for (ukid, term, sem), group in grouped:
        row = {
            "student_ukid": ukid,
            "term_name": term,
            "sem_year_no": sem
        }
        
        tot_max = tot_min = tot_marks = tot_grade_point = tot_credits = tot_credit_points = 0
        
        for i, (_, course) in enumerate(group.iterrows(), 1):
            # Internal / External bifurcation. When neither component is recorded for a
            # subject, fall back to putting the full marks under Internal and 0 External.
            internal_val = course.get('Internal')
            external_val = course.get('External')
            total_marks_val = course.get("marks", 0) if pd.notna(course.get("marks")) else 0
            if pd.isna(internal_val) and pd.isna(external_val):
                internal_val = total_marks_val
                external_val = 0

            row[f"SUB{i}NM"] = course["course_name"]
            row[f"SUB{i}"] = course["course_code"]
            row[f"SUB{i}MAX"] = course.get("maximum_marks", 0)
            row[f"SUB{i}MIN"] = course.get("minimum_marks", 0)
            # Internal / External max & min marks (from the examination schema)
            row[f"SUB{i}_IntMax"] = course.get("max_internal_marks", 0)
            row[f"SUB{i}_IntMin"] = course.get("min_internal_marks", 0)
            row[f"SUB{i}_ExtMax"] = course.get("max_external_marks", 0)
            row[f"SUB{i}_ExtMin"] = course.get("min_external_marks", 0)
            # Internal / External availed (scored) marks
            row[f"SUB{i}_IntMarks"] = internal_val
            row[f"SUB{i}_ExtMarks"] = external_val
            row[f"SUB{i}_SESSION"] = ''
            row[f"SUB{i}_TH_MAX"] = ''
            row[f"SUB{i}_TH_MIN"] = ''
            row[f"SUB{i}_PR_MAX"] = ''
            row[f"SUB{i}_PR_MIN"] = ''
            row[f"SUB{i}_CE_MAX"] = ''
            row[f"SUB{i}_CE_MIN"] = ''
            row[f"SUB{i}_VV_MAX"] = ''
            row[f"SUB{i}_VV_MIN"] = ''
            row[f"SUB{i}_VV_GRADE"] = ''
            row[f"SUB{i}_TH_MRKS"] = ''
            row[f"SUB{i}_TH_CE_MAX"] = ''
            row[f"SUB{i}_TH_CE_MRKS"] = ''
            row[f"SUB{i}_TH_GRADE"] = ''
            row[f"SUB{i}_TH_AGGREGATE"] = ''
            row[f"SUB{i}_PR_AGGREGATE"] = ''
            row[f"SUB{i}_PR_MRKS"] = ''
            row[f"SUB{i}_PR_GRADE"] = ''
            row[f"SUB{i}_PR_CE_MAX"] = ''
            row[f"SUB{i}_PR_CE_MRKS"] = ''
            row[f"SUB{i}_PR_HOURS"] = ''
            row[f"SUB{i}_TH_HOURS"] = ''
            row[f"SUB{i}_TT_HOURS"] = ''
            row[f"SUB{i}_CE_WEIGHT_MRKS"] = ''
            row[f"SUB{i}_CE_MRKS"] = ''
            row[f"SUB{i}_CE_GRADE"] = ''
            row[f"SUB{i}_CE1_MRKS"] = ''
            row[f"SUB{i}_CE1_GRADE"] = ''
            row[f"SUB{i}_CE2_MRKS"] = ''
            row[f"SUB{i}_CE2_GRADE"] = ''
            row[f"SUB{i}_CE3_MRKS"] = ''
            row[f"SUB{i}_CE3_GRADE"] = ''
            row[f"SUB{i}_CE4_MRKS"] = ''
            row[f"SUB{i}_CE4_GRADE"] = ''
            row[f"SUB{i}_VV_MRKS"] = ''
            row[f"SUB{i}_PAPER1_MRKS"] = ''
            row[f"SUB{i}_PAPER2_MRKS"] = ''
            row[f"SUB{i}_PAPER3_MRKS"] = ''
            row[f"SUB{i}_PAPER4_MRKS"] = ''
            row[f"SUB{i}_PAPER1_PR_MRKS"] = ''
            row[f"SUB{i}_PAPER2_PR_MRKS"] = ''
            row[f"SUB{i}_PAPER3_PR_MRKS"] = ''
            row[f"SUB{i}_PAPER1_CE_MRKS"] = ''
            row[f"SUB{i}_PAPER2_CE_MRKS"] = ''
            row[f"SUB{i}_PAPER3_CE_MRKS"] = ''
            row[f"SUB{i}_PAPER1_MRKS_SH"] = ''
            row[f"SUB{i}_PAPER1_CE_MRKS_SH"] = ''
            row[f"SUB{i}_PAPER1_PR_MRKS_SH"] = ''
            row[f"SUB{i}_PAPER2_MRKS_SH"] = ''
            row[f"SUB{i}_PAPER2_CE_MRKS_SH"] = ''
            row[f"SUB{i}_PAPER2_PR_MRKS_SH"] = ''
            row[f"SUB{i}_PAPER3_MRKS_SH"] = ''
            row[f"SUB{i}_PAPER3_CE_MRKS_SH"] = ''
            row[f"SUB{i}_PAPER3_PR_MRKS_SH"] = ''
            row[f"SUB{i}_MAX_MRKS_SH"] = ''
            row[f"SUB{i}_MAX_CE_MRKS_SH"] = ''
            row[f"SUB{i}_MAX_PR_MRKS_SH"] = ''
            row[f"SUB{i}_MIN_MRKS_SH"] = ''
            row[f"SUB{i}_MIN_CE_MRKS_SH"] = ''
            row[f"SUB{i}_MIN_PR_MRKS_SH"] = ''
            row[f"SUB{i}_LAB1_MRKS"] = ''
            row[f"SUB{i}_LAB2_MRKS"] = ''
            row[f"SUB{i}_LAB3_MRKS"] = ''
            row[f"SUB{i}_LAB4_MRKS"] = ''
            row[f"SUB{i}_LAB1_GRADE"] = ''
            row[f"SUB{i}_LAB2_GRADE"] = ''
            row[f"SUB{i}_LAB3_GRADE"] = ''
            row[f"SUB{i}_LAB4_GRADE"] = ''
            row[f"SUB{i}_REPORT_MRKS"] = ''
            row[f"SUB{i}_REPORT_GRADE"] = ''
            row[f"SUB{i}_PRO_MRKS"] = ''
            row[f"SUB{i}_PRO_CE_MRKS"] = ''
            row[f"SUB{i}_TEE_PR_MRKS"] = ''
            row[f"SUB{i}_TEE_TH_MRKS"] = ''
            row[f"SUB{i}_TEE_PR_GRADE"] = ''
            row[f"SUB{i}_TEE_TH_GRADE"] = ''
            row[f"SUB{i}_TEE_WEIGHT_MRKS"] = ''
            row[f"SUB{i}_TYPE"] = ''
            row[f"SUB{i}_TOT"] = course.get("marks", 0) if pd.notna(course.get("marks")) else 0
            row[f"SUB{i}_CE_TOT"] = ''
            row[f"SUB{i}_PR_TOT"] = ''
            row[f"SUB{i}_REMARKS"] = ''
            row[f"SUB{i}_STATUS"] = course.get("is_failed", "PASS")
            row[f"SUB{i}_GRADE"] = course.get("grade", "")
            row[f"SUB{i}_GRADE_POINTS"] = course.get("grade_point", 0) if pd.notna(course.get("grade_point")) else 0
            row[f"SUB{i}_CREDIT"] = course.get("course_credits", 0) if pd.notna(course.get("course_credits")) else 0
            row[f"SUB{i}_CREDIT_POINTS"] = course.get("credit_points", 0) if pd.notna(course.get("credit_points")) else 0
            row[f"SUB{i}_CREDIT_ELIGIBILITY"] = ''
            row[f"SUB{i}_CREDIT_HOURS"] = ''
            row[f"SUB{i}_PAPER1_STATUS"] = ''
            row[f"SUB{i}_PAPER2_STATUS"] = ''
            row[f"SUB{i}_PAPER3_STATUS"] = ''
            row[f"SUB{i}_PAPER4_STATUS"] = ''
            row[f"SUB{i}_GRACE"] = ''
            row[f"SUB{i}_GROUP"] = ''
            row[f"SUB{i}_GROUP_CODE"] = ''
            row[f"SUB{i}_GROUP_MAX"] = ''
            row[f"SUB{i}_GROUP_MIN"] = ''
            row[f"SUB{i}_GROUP_TOT"] = ''
            row[f"SUB{i}NON_CREDIT_HOURS"] = ''
            
            tot_max += course.get("maximum_marks", 0) if pd.notna(course.get("maximum_marks")) else 0
            tot_min += course.get("minimum_marks", 0) if pd.notna(course.get("minimum_marks")) else 0
            tot_marks += course.get("marks", 0) if pd.notna(course.get("marks")) else 0
            tot_grade_point += course.get("grade_point", 0) if pd.notna(course.get("grade_point")) else 0
            tot_credits += course.get("course_credits", 0) if pd.notna(course.get("course_credits")) else 0
            tot_credit_points += course.get("credit_points", 0) if pd.notna(course.get("credit_points")) else 0
        
        # Get SGPA and CGPA from the last course in group (they should be same for all courses)
        row["SGPA"] = group.iloc[-1].get('sgpa') if 'sgpa' in group.columns else None
        row["CGPA"] = group.iloc[-1].get('cgpa') if 'cgpa' in group.columns else None
        row["TERM_TYPE"] = group.iloc[-1].get('system', '')

        # SESSION = the term's academic-year span (e.g. 2024-2025), same for all courses in group.
        ay_start = group.iloc[-1].get('acad_year_start') if 'acad_year_start' in group.columns else None
        ay_end = group.iloc[-1].get('acad_year_end') if 'acad_year_end' in group.columns else None
        if pd.notna(ay_start) and pd.notna(ay_end):
            row["SESSION"] = f"{int(ay_start)}-{int(ay_end)}"
        else:
            row["SESSION"] = ''

        # NCrF level — derived from programme type + year of study (same for all courses in group).
        # Stored historically per term, not from the student's current/latest level.
        ncrf_ptype = group.iloc[-1].get('programme_type') if 'programme_type' in group.columns else None
        ncrf_yos = group.iloc[-1].get('year_of_study') if 'year_of_study' in group.columns else None
        row["NCRF_LEVEL"] = compute_ncrf_level(ncrf_ptype, ncrf_yos)
        
        row["TOT_MAX"] = tot_max
        row["TOT_MIN"] = tot_min
        row["TOT_MRKS"] = tot_marks
        row["TOT_MRKS_WRDS"] = num2words(int(tot_marks)).title() if tot_marks > 0 else ''
        row["TOT_GRADE_POINTS"] = tot_grade_point
        row["TOT_CREDIT"] = tot_credits
        row["TOT_CREDIT_POINTS"] = tot_credit_points
        
        max_courses = max(max_courses, len(group))
        records.append(row)
    
    final_df = pd.DataFrame(records)
    
    # Create column order
    base_cols = ["student_ukid", "term_name", "sem_year_no"]
    other_cols = ["SGPA", "CGPA", "TERM_TYPE", "NCRF_LEVEL", "SESSION"]
    course_cols = []
    for i in range(1, max_courses + 1):
        course_cols += [
            f"SUB{i}NM", f"SUB{i}", f"SUB{i}MAX", f"SUB{i}MIN",
            f"SUB{i}_IntMax", f"SUB{i}_IntMin", f"SUB{i}_ExtMax", f"SUB{i}_ExtMin",
            f"SUB{i}_IntMarks", f"SUB{i}_ExtMarks",
            f"SUB{i}_SESSION", f"SUB{i}_TH_MAX", f"SUB{i}_TH_MIN",
            f"SUB{i}_PR_MAX", f"SUB{i}_PR_MIN", f"SUB{i}_CE_MAX", f"SUB{i}_CE_MIN", f"SUB{i}_VV_MAX", f"SUB{i}_VV_MIN",
            f"SUB{i}_VV_GRADE", f"SUB{i}_TH_MRKS", f"SUB{i}_TH_CE_MAX", f"SUB{i}_TH_CE_MRKS", f"SUB{i}_TH_GRADE",
            f"SUB{i}_TH_AGGREGATE", f"SUB{i}_PR_AGGREGATE", f"SUB{i}_PR_MRKS", f"SUB{i}_PR_GRADE", f"SUB{i}_PR_CE_MAX",
            f"SUB{i}_PR_CE_MRKS", f"SUB{i}_PR_HOURS", f"SUB{i}_TH_HOURS", f"SUB{i}_TT_HOURS", f"SUB{i}_CE_WEIGHT_MRKS",
            f"SUB{i}_CE_MRKS", f"SUB{i}_CE_GRADE", f"SUB{i}_CE1_MRKS", f"SUB{i}_CE1_GRADE", f"SUB{i}_CE2_MRKS",
            f"SUB{i}_CE2_GRADE", f"SUB{i}_CE3_MRKS", f"SUB{i}_CE3_GRADE", f"SUB{i}_CE4_MRKS", f"SUB{i}_CE4_GRADE",
            f"SUB{i}_VV_MRKS", f"SUB{i}_PAPER1_MRKS", f"SUB{i}_PAPER2_MRKS", f"SUB{i}_PAPER3_MRKS", f"SUB{i}_PAPER4_MRKS",
            f"SUB{i}_PAPER1_PR_MRKS", f"SUB{i}_PAPER2_PR_MRKS", f"SUB{i}_PAPER3_PR_MRKS", f"SUB{i}_PAPER1_CE_MRKS",
            f"SUB{i}_PAPER2_CE_MRKS", f"SUB{i}_PAPER3_CE_MRKS", f"SUB{i}_PAPER1_MRKS_SH", f"SUB{i}_PAPER1_CE_MRKS_SH",
            f"SUB{i}_PAPER1_PR_MRKS_SH", f"SUB{i}_PAPER2_MRKS_SH", f"SUB{i}_PAPER2_CE_MRKS_SH", f"SUB{i}_PAPER2_PR_MRKS_SH",
            f"SUB{i}_PAPER3_MRKS_SH", f"SUB{i}_PAPER3_CE_MRKS_SH", f"SUB{i}_PAPER3_PR_MRKS_SH", f"SUB{i}_MAX_MRKS_SH",
            f"SUB{i}_MAX_CE_MRKS_SH", f"SUB{i}_MAX_PR_MRKS_SH", f"SUB{i}_MIN_MRKS_SH", f"SUB{i}_MIN_CE_MRKS_SH",
            f"SUB{i}_MIN_PR_MRKS_SH", f"SUB{i}_LAB1_MRKS", f"SUB{i}_LAB2_MRKS", f"SUB{i}_LAB3_MRKS", f"SUB{i}_LAB4_MRKS",
            f"SUB{i}_LAB1_GRADE", f"SUB{i}_LAB2_GRADE", f"SUB{i}_LAB3_GRADE", f"SUB{i}_LAB4_GRADE", f"SUB{i}_REPORT_MRKS",
            f"SUB{i}_REPORT_GRADE", f"SUB{i}_PRO_MRKS", f"SUB{i}_PRO_CE_MRKS", f"SUB{i}_TEE_PR_MRKS", f"SUB{i}_TEE_TH_MRKS",
            f"SUB{i}_TEE_PR_GRADE", f"SUB{i}_TEE_TH_GRADE", f"SUB{i}_TEE_WEIGHT_MRKS", f"SUB{i}_TYPE",
            f"SUB{i}_TOT", f"SUB{i}_CE_TOT", f"SUB{i}_PR_TOT", f"SUB{i}_REMARKS",
            f"SUB{i}_STATUS", f"SUB{i}_GRADE", f"SUB{i}_GRADE_POINTS",
            f"SUB{i}_CREDIT", f"SUB{i}_CREDIT_POINTS",
            f"SUB{i}CREDIT_ELIGIBILITY", f"SUB{i}_CREDIT_HOURS", f"SUB{i}_PAPER1_STATUS", f"SUB{i}_PAPER2_STATUS",
            f"SUB{i}_PAPER3_STATUS", f"SUB{i}_PAPER4_STATUS", f"SUB{i}_GRACE", f"SUB{i}_GROUP",
            f"SUB{i}_GROUP_CODE", f"SUB{i}_GROUP_MAX", f"SUB{i}_GROUP_MIN", f"SUB{i}_GROUP_TOT", f"SUB{i}_NON_CREDIT_HOURS"
        ]
    total_cols = ["TOT_MAX", "TOT_MIN", "TOT_MRKS", "TOT_MRKS_WRDS", "TOT_GRADE_POINTS", "TOT_CREDIT", "TOT_CREDIT_POINTS"]
    
    final_df = final_df.reindex(columns=base_cols + other_cols + course_cols + total_cols)
    
    return final_df

def merge_with_user_details(df_courses, df_user_details):
    """Merge course data with user details"""
    logger.info("Merging course data with user details...")
    
    merged_df = pd.merge(df_user_details, df_courses, on="student_ukid", how="inner")
    return merged_df

def format_final_report(df):
    """Format final report with column ordering and transformations"""
    logger.info("Formatting final report...")

    # Organisation-level columns (ORG_*) are the same institution for every student,
    # so force them to a single value taken from the first row (first non-null, to
    # avoid picking up an empty leading cell) and broadcast it to all rows.
    if not df.empty:
        org_cols = [col for col in df.columns if col.startswith("ORG_")]
        for col in org_cols:
            non_null = df[col].dropna()
            df[col] = non_null.iloc[0] if not non_null.empty else df[col].iloc[0]

    # Rename sem_year_no to SEM
    df.rename(columns={"sem_year_no": "SEM"}, inplace=True)
    
    # Convert SEM to Roman numerals
    roman_map = {
        1: 'I', 2: 'II', 3: 'III', 4: 'IV', 5: 'V',
        6: 'VI', 7: 'VII', 8: 'VIII', 9: 'IX', 10: 'X',
        11: 'XI', 12: 'XII', 13: 'XIII', 14: 'XIV', 15: 'XV'
    }
    df['SEM'] = df['SEM'].map(roman_map).fillna(df['SEM'])
    
    # Ensure ABC ID column exports as integer instead of text
    abc_id_col = "ABC_ACCOUNT_ID"
    if abc_id_col in df.columns:
        df[abc_id_col] = pd.to_numeric(df[abc_id_col], errors="coerce").astype("Int64")
    
    # Calculate RESULT based on status columns
    status_cols = [col for col in df.columns if col.endswith("_STATUS")]
    if status_cols:
        df["RESULT"] = df[status_cols].eq("FAIL").any(axis=1).map({True: "FAIL", False: "PASS"})
    else:
        df["RESULT"] = "PASS"
    
    # Define desired column order
    desired_order = [
        "student_ukid", "term_name", "ORG_CODE", "ORG_NAME", "ORG_NAME_L", "ORG_ADDRESS", "ORG_CITY", "ORG_STATE", "ORG_PIN",
        "ACADEMIC_COURSE_ID", "COURSE_NAME", "COURSE_NAME_L", "COURSE_SUBTITLE", "ADMISSION_YEAR",
        "INTR_COURSE_NAME_FIRST", "INTR_COURSE_NAME_SECOND", "DEPARTMENT", "STREAM", "STREAM_L",
        "STREAM_SECOND", "STREAM_SECOND_L", "SPECIALIZATION_MAJOR", "SPECIALIZATION_MINOR",
        "SESSION", "REGN_NO", "APPLICATION_NUMBER", "RROLL", "ABC_ACCOUNT_ID", "CNAME", "AADHAAR_NAME", "GENDER", "DOB",
        "BLOOD_GROUP", "CASTE", "RELIGION", "NATIONALITY", "PH", "MOBILE", "EMAIL", "FNAME",
        "MNAME", "GNAME", "STUDENT_ADDRESS", "PHOTO", "MRKS_REC_STATUS", "RESULT", "RESULT_TH",
        "RESULT_PR", "YEAR", "MONTH", "DIVISION", "GRADE", "PERCENT", "DOR", "DOI", "DOV", "DOE", "DOP",
        "DOQ", "DOS", "THESIS", "REMARKS", "CERT_NO", "MEDIUM", "SEM", "CENTRE_NAME", "EXAM_TYPE", "TERM_TYPE",
        "TOT", "TOT_MAX", "TOT_MIN", "TOT_MRKS", "TOT_MRKS_WRDS", "TOT_MRKS_MIN",
        "TOT_TH_MAX", "TOT_TH_MIN", "TOT_TH_MRKS", "TOT_PR_MAX", "TOT_PR_MIN", "TOT_PR_MRKS",
        "TOT_CE_MAX", "TOT_CE_MIN", "TOT_CE_MRKS", "TOT_VV_MAX", "TOT_VV_MIN", "TOT_VV_MRKS",
        "TOT_PR_CE_MAX", "TOT_PR_CE_MRKS", "TOT_TH_CE_MAX", "TOT_TH_CE_MRKS", "PREV_TOT_MRKS",
        "PREV_TOT_MRKS_MAX", "PREV_TOT_MRKS_MIN", "GRAND_TOT_MAX", "GRAND_TOT_MIN",
        "GRAND_TOT_MRKS", "TOT_GRADE", "TOT_GRADE_POINTS", "TOT_CREDIT", "TOT_CREDIT_POINTS",
        "GRAND_TOT_GRADE_POINTS", "GRAND_TOT_CREDIT", "GRAND_TOT_CREDIT_POINTS", "CGPA",
        "TOT_CGPA_MINOR", "TOT_CREDIT_MINOR", "CGPA_SCALE", "SGPA", "GPA",
        "INTR_CGPA_FIRST", "INTR_CGPA_SECOND"
    ]
    
    remaining_cols = [col for col in df.columns if col not in desired_order]
    final_column_order = desired_order + remaining_cols
    
    # Reorder columns (only include columns that exist)
    final_column_order = [col for col in final_column_order if col in df.columns]
    final_column_order.extend([col for col in remaining_cols if col not in final_column_order])
    
    df_reordered = df.reindex(columns=final_column_order)
    
    return df_reordered

# ============================================================================
# TEMPLATE COLUMN FILTERING
# ============================================================================

SUBJECT_COL_RE = re.compile(r'^SUB(\d+)(.*)$')


def _actual_max_subjects(df):
    """Return the highest subject index that has real subject data.

    A subject number is considered populated if at least one row has a
    non-empty course code (SUBn) or course name (SUBnNM). This prevents
    trailing empty subject groups from being emitted when the global
    column set is wider than the subjects actually present in a term.
    """
    max_with_data = 0
    for col in df.columns:
        m = SUBJECT_COL_RE.match(col)
        if not m:
            continue
        suffix = m.group(2)
        if suffix not in ('', 'NM'):
            continue
        series = df[col].replace('', np.nan)
        if series.notna().any():
            max_with_data = max(max_with_data, int(m.group(1)))
    return max_with_data


def load_template_columns(template_path):
    """Read the header row (plus the first data row, if any) of the uploaded template file.

    Returns (columns, first_row): columns is the header in order; first_row is a dict
    of the first data row's values (empty dict if the template has no data rows). This
    lets institution-constant fields already filled in by the template (e.g. ORG_CODE)
    be reused for every student instead of being left blank.
    """
    p = Path(template_path)
    if not p.exists():
        raise FileNotFoundError(f"Template file not found: {template_path}")
    if p.suffix.lower() in ('.xlsx', '.xls'):
        tdf = pd.read_excel(p, nrows=1)
    else:
        tdf = pd.read_csv(p, nrows=1)
    columns = list(tdf.columns)
    first_row = tdf.iloc[0].to_dict() if len(tdf) else {}
    return columns, first_row


def apply_template_columns(df, template_cols):
    """Restrict df to the template's columns, expanding the single subject block
    (SUB1...) found in the template to cover every subject present in df.

    The template lists subject columns once (for subject 1, e.g. after DEPARTMENT).
    That same block of columns is repeated for SUB2, SUB3, ... up to the maximum
    number of subjects produced for any student. All other (student-level) columns
    are kept exactly as they appear in the template; any column not produced by the
    report is added empty so the output matches the template exactly.

    Empty trailing subject groups (no course code or name for that subject number
    in any row) are omitted so the output does not contain blank SUBn* columns.
    """
    logger.info("Applying template columns...")

    # Determine the max subject index that actually has data. Using the column
    # presence alone would keep empty groups generated because another term or
    # student had more subjects.
    max_subjects = _actual_max_subjects(df)
    if max_subjects == 0:
        max_subjects = 1  # keep at least one subject block if the template expects it

    # Subject-column suffixes from the template, in template order (e.g. 'NM', '', '_TOT').
    # Only take the FIRST subject block — the template may list more than one sample
    # subject (SUB1..., SUB2...); we replicate a single block, not all of them.
    subject_suffixes = []
    first_subject_num = None
    for col in template_cols:
        m = SUBJECT_COL_RE.match(col)
        if m:
            if first_subject_num is None:
                first_subject_num = m.group(1)
            if m.group(1) == first_subject_num:
                subject_suffixes.append(m.group(2))

    # Build the final ordered column list: keep template order, but at the position
    # of the first subject column, expand the whole subject block for subjects 1..N.
    final_cols = []
    expanded = False
    for col in template_cols:
        if SUBJECT_COL_RE.match(col):
            if not expanded:
                for i in range(1, max_subjects + 1):
                    for suffix in subject_suffixes:
                        final_cols.append(f"SUB{i}{suffix}")
                expanded = True
            # other subject columns from the template are part of the same block; skip
            continue
        final_cols.append(col)

    # Add any template columns the report didn't produce as empty columns
    for col in final_cols:
        if col not in df.columns:
            df[col] = ''

    return df[final_cols]


# ============================================================================
# MAIN FUNCTION
# ============================================================================

def main():
    print("=" * 60)
    print("NAD REPORT GENERATOR  (file input — no DB connection)")
    print("=" * 60)

    tenant_name = input("\nEnter tenant / institute name (used for the output folder): ").strip()
    if not tenant_name:
        print("Error: Tenant name cannot be empty!")
        return

    exam_type_input = input("Enter exam type (0 for Exam, 1 for Re-exam): ").strip()
    if exam_type_input not in ['0', '1']:
        print("Error: Exam type must be 0 (Exam) or 1 (Re-exam)!")
        return
    is_re_exam = (exam_type_input == '1')
    print(f"\nUsing {'RE-EXAM' if is_re_exam else 'NORMAL EXAM'} mode")

    template_path = input("\nEnter path to template file (defines output columns): ").strip().strip('"')
    if not template_path:
        print("Error: Template file path cannot be empty!")
        return
    try:
        template_cols, template_row = load_template_columns(template_path)
    except Exception as e:
        print(f"Error: Could not read template file - {e}")
        return
    print(f"Loaded {len(template_cols)} columns from template")

    org_code_value = template_row.get('ORG_CODE')
    if org_code_value is None or pd.isna(org_code_value) or str(org_code_value).strip() == '':
        org_code_value = None
    else:
        org_code_value = str(org_code_value).strip()

    template_set = set(template_cols)

    def _ask_if_in_template(col, label):
        if col in template_set:
            return input(f"Enter {label} ({col}): ").strip()
        return ''

    doi_input = _ask_if_in_template('DOI', 'Date of Issue')

    month_input = year_input = ''
    if 'MONTH' in template_set or 'YEAR' in template_set:
        my_raw = input("Enter Month and Year of Exam (e.g. June 2024): ").strip()
        year_match = re.search(r'\d{4}', my_raw)
        if year_match:
            year_input = year_match.group(0)
            month_input = my_raw.replace(year_input, '').strip(' /,-').strip()
        else:
            month_input = my_raw

    # Load query result files
    print("\nLoading query result files...")
    try:
        df_exam_raw, df_students = load_inputs(EXAM_DATA_PATH, STUDENT_DETAILS_PATH)
        df_exam, df_int_ext = prepare_exam_data(df_exam_raw, is_re_exam)
        if df_exam.empty:
            print("Error: No exam data found!")
            return
        student_ukids = df_exam['student_ukid'].dropna().unique().tolist()
        logger.info(f"Found {len(student_ukids)} unique students")
        df_user_details = prepare_user_details(df_students, student_ukids)
    except Exception as e:
        print(f"Error: {e}")
        return

    print("\nProcessing data...")
    # SGPA / CGPA already come joined in Query 1 (per exam), so no separate merge step.
    df_exam = process_course_data(df_exam)
    df_courses = create_course_records(df_exam, df_int_ext)
    df_merged = merge_with_user_details(df_courses, df_user_details)

    if df_merged.empty:
        print("Error: No rows after joining the exam data with the student details — "
              "check that both files are for the same students / tenant.")
        return

    df_merged['EXAM_TYPE'] = 'Backlog' if is_re_exam else 'Regular'
    df_merged['DOI'] = doi_input
    df_merged['MONTH'] = month_input
    df_merged['YEAR'] = year_input
    df_merged['ORG_CODE'] = org_code_value

    df_final = format_final_report(df_merged)

    output_dir = Path(r"C:\Users\suraj\OneDrive\Desktop\NAD Report Outputs")
    tenant_output_dir = output_dir / tenant_name
    tenant_output_dir.mkdir(parents=True, exist_ok=True)

    print(f"\n{'=' * 60}")
    print("NAD REPORT GENERATION COMPLETE!")
    print(f"{'=' * 60}")

    if 'term_name' in df_final.columns:
        for term_name, df_term in df_final.groupby('term_name'):
            df_term_out = apply_template_columns(df_term.copy(), template_cols)
            term_name_clean = str(term_name).replace('/', '_').replace('\\', '_').replace(':', '_')
            output_file = tenant_output_dir / f"NAD_{term_name_clean}.xlsx"
            df_term_out.to_excel(output_file, index=False)
            print(f"Report saved: {output_file} ({len(df_term_out)} rows)")
    else:
        df_out = apply_template_columns(df_final, template_cols)
        output_file = tenant_output_dir / "NAD_Report.xlsx"
        df_out.to_excel(output_file, index=False)
        print(f"Report saved: {output_file} ({len(df_out)} rows)")

    print(f"Location: {tenant_output_dir}")


if __name__ == "__main__":
    main()
