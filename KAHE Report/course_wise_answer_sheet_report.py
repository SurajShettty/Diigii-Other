"""
Generate course-wise answer sheet reports from a CSV export.

Usage:
  python course_wise_answer_sheet_report.py

Set INPUT_CSV_PATH below to your CSV file before running.

The CSV must contain these columns (export of the query below):
  term_course_id, term_id, term_name, registration_id,
  answer_sheet_number, course_code, course_name

Reference query (replace the IN (...) values with your schedule/term ids):

    SELECT
        tc.id AS term_course_id,
        tc.term_id,
        t.name AS term_name,
        ua.registration_id,
        eaas.answer_sheet_number,
        co.course_code,
        co.course_name
    FROM ems_assessment ea
    INNER JOIN term_course tc ON tc.id = ea.term_course_id
    INNER JOIN course co ON tc.course_id = co.course_id
    INNER JOIN term t ON t.id = tc.term_id
    INNER JOIN ems_assessment_question_paper eaqp ON ea.id = eaqp.assessment_id
    INNER JOIN ems_assessment_answer_sheet eaas ON eaas.question_paper_id = eaqp.id
    INNER JOIN user_attributes ua ON ua.ukid = eaas.examinee_ukid
    WHERE ea.assessment_schedule_id IN (49)
      AND tc.term_id IN (6);

SELECT
  *
FROM (
  /* SHARDINGSPHERE_HINT: DATA_SOURCE_NAME=ds_{{ url_param('schema', 'dummy_tenant') }} */

SELECT
    tc.id AS term_course_id,
    tc.term_id,
    t.name AS term_name,
    ua.registration_id,
    eaas.answer_sheet_number,
    co.course_code,
    co.course_name

FROM ems_assessment ea

INNER JOIN term_course tc
    ON tc.id = ea.term_course_id

INNER JOIN course co
    ON tc.course_id = co.course_id

INNER JOIN term t
    ON t.id = tc.term_id

INNER JOIN ems_assessment_question_paper eaqp
    ON ea.id = eaqp.assessment_id

INNER JOIN ems_assessment_answer_sheet eaas
    ON eaas.question_paper_id = eaqp.id

INNER JOIN user_attributes ua
    ON ua.ukid = eaas.examinee_ukid

WHERE ea.assessment_schedule_id IN (4)
  AND tc.term_id IN (6)

ORDER BY
    tc.id,
    ua.registration_id

) AS t

http://dashboard.digii.internal/sqllab/?schema=university

"""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd


# Input CSV path - update this before running.
INPUT_CSV_PATH = Path.home() / "Downloads" / "sqllab_untitled_query_1_20261208T061101.csv"
DEFAULT_OUTPUT_DIR = Path.home() / "Downloads" / "KAHE Answer Sheets"

REQUIRED_COLS = [
    "term_course_id",
    "term_id",
    "term_name",
    "registration_id",
    "answer_sheet_number",
    "course_code",
    "course_name",
]


def sanitize_filename(value: str) -> str:
    # Keep names safe for Windows file system.
    safe = re.sub(r'[<>:"/\\|?*]', "_", str(value).strip())
    safe = re.sub(r"\s+", " ", safe).strip(" .")
    return safe or "course"


def read_report_data(csv_path: Path) -> pd.DataFrame:
    # Read everything as text so registration IDs / answer sheet numbers keep
    # leading zeros and are not turned into floats.
    df = pd.read_csv(csv_path, dtype=str, encoding="utf-8-sig", keep_default_na=False)
    df.columns = [c.strip().lower() for c in df.columns]
    df = df.replace("", pd.NA)

    missing = [c for c in REQUIRED_COLS if c not in df.columns]
    if missing:
        raise ValueError(
            f"CSV is missing required column(s): {', '.join(missing)}. "
            f"Found: {', '.join(df.columns)}"
        )
    return df


def write_course_files(df: pd.DataFrame, output_dir: Path) -> list[Path]:
    if df.empty:
        return []

    output_dir.mkdir(parents=True, exist_ok=True)
    written_files: list[Path] = []

    # One file per term_course (tc.id). Grouping only by course_name/course_code merges
    # sections and cross-term offerings that share the same catalogue course.
    for term_course_id, group_df in df.groupby("term_course_id", dropna=False):
        course_code = group_df["course_code"].iloc[0]
        base = sanitize_filename(course_code if pd.notna(course_code) else "course")
        # term_course_id keeps filenames unique when the same course title appears twice.
        tcid_str = "unknown" if pd.isna(term_course_id) else sanitize_filename(term_course_id)
        file_name = f"{base}_{tcid_str}.xlsx"

        out_path = output_dir / file_name
        out_df = group_df[["term_name", "registration_id", "answer_sheet_number", "course_code"]].copy()
        out_df.columns = ["Term Name", "Registration ID", "Answer Sheet Number", "Course Code"]
        out_df.to_excel(out_path, index=False, engine="openpyxl")
        written_files.append(out_path)

    return written_files


def main() -> None:
    csv_path = INPUT_CSV_PATH
    if not csv_path.is_file():
        print(f"Input CSV not found: {csv_path}")
        return
    output_dir = DEFAULT_OUTPUT_DIR

    df = read_report_data(csv_path)

    files = write_course_files(df, output_dir)
    if not files:
        print("No rows found in the CSV. No files generated.")
        return

    print(f"Generated {len(files)} file(s) in: {output_dir}")
    print("(Each file is one term_course_id from the CSV.)")
    for file_path in files:
        print(f" - {file_path}")


if __name__ == "__main__":
    main()
