"""
Monthly Active Users by User Type - run across every schema on one MySQL server
and save all results in a single Excel sheet with college_id / college_url /
college_name columns.

Fill in DB_CONFIG below, then run:
    python mau_by_user_type_all_schemas.py
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

import mysql.connector
import pandas as pd
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

# ---------------------------------------------------------------- config ----
DB_CONFIG = {
    "host": "hub-india-west-prod1-read-mysql.mysql.database.azure.com",
    "port": 3306,
    "user": "slave_reader",
    "password": "g3aGRWhiHQDjKlHQE6PzljNVsEXE",
}

# Leave empty to run on every schema on the server; or list specific ones.
ONLY_SCHEMAS: list[str] = []

MAX_WORKERS = 6
CONNECT_TIMEOUT = 20
OUTPUT_DIR = Path.home() / "Downloads"
SYSTEM_SCHEMAS = {"information_schema", "mysql", "performance_schema", "sys"}

QUERY = """
SELECT
    DATE_FORMAT(ld.timestamp, '%b %Y')                                              AS `month`,
    COUNT(DISTINCT CASE WHEN ua.user_type = 'student'             THEN ld.ukid END) AS student_users,
    COUNT(DISTINCT CASE WHEN ua.user_type = 'faculty'             THEN ld.ukid END) AS faculty_users,
    COUNT(DISTINCT CASE WHEN ua.user_type = 'administrator'       THEN ld.ukid END) AS administrator_users,
    COUNT(DISTINCT CASE WHEN ua.user_type = 'prospective_student' THEN ld.ukid END) AS prospective_student_users,
    COUNT(DISTINCT CASE WHEN ua.user_type IS NULL
                          OR ua.user_type NOT IN ('student', 'faculty', 'administrator', 'prospective_student')
                        THEN ld.ukid END)                                           AS other_users,
    COUNT(DISTINCT ld.ukid)                                                         AS total_active_users
FROM login_details ld
LEFT JOIN user_attributes ua ON ua.ukid = ld.ukid
WHERE ld.success = 1
GROUP BY DATE_FORMAT(ld.timestamp, '%Y-%m'), DATE_FORMAT(ld.timestamp, '%b %Y')
ORDER BY DATE_FORMAT(ld.timestamp, '%Y-%m')
"""

REQUIRED_TABLES = ("login_details", "user_attributes")
# Output column -> column in each schema's `college` table.
COLLEGE_COLUMNS = {
    "college_id": "college_id",
    "college_url": "cp_url",
    "college_name": "college_name",
}
# -----------------------------------------------------------------------------


def connect(database: str | None = None):
    cfg = dict(DB_CONFIG, connection_timeout=CONNECT_TIMEOUT)
    if database:
        cfg["database"] = database
    return mysql.connector.connect(**cfg)


def list_schemas() -> tuple[list[str], dict[str, str]]:
    """Return (schemas to run, schemas skipped -> reason)."""
    conn = connect()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT table_schema, table_name FROM information_schema.tables "
            "WHERE table_name IN (%s, %s, 'college')", REQUIRED_TABLES
        )
        tables: dict[str, set[str]] = {}
        for schema, table in cur.fetchall():
            tables.setdefault(schema, set()).add(table.lower())
        cur.execute("SHOW DATABASES")
        all_schemas = [r[0] for r in cur.fetchall() if r[0].lower() not in SYSTEM_SCHEMAS]
        cur.close()
    finally:
        conn.close()

    if ONLY_SCHEMAS:
        all_schemas = [s for s in all_schemas if s in ONLY_SCHEMAS]

    run, skipped = [], {}
    for s in sorted(all_schemas):
        missing = [t for t in REQUIRED_TABLES if t not in tables.get(s, set())]
        if missing:
            skipped[s] = "missing table(s): " + ", ".join(missing)
        else:
            run.append(s)
    return run, skipped


def college_info(cur, schema: str) -> dict[str, str]:
    """Values from the `college` table; several colleges are joined with ', '."""
    try:
        cur.execute("SELECT * FROM college")
        cols = [c.lower() for c in cur.column_names]
        rows = cur.fetchall()
    except mysql.connector.Error:
        return {k: "" for k in COLLEGE_COLUMNS}
    info = {}
    for out_col, src_col in COLLEGE_COLUMNS.items():
        if src_col not in cols:
            info[out_col] = ""
            continue
        idx = cols.index(src_col)
        values = [str(r[idx]) for r in rows if r[idx] not in (None, "")]
        info[out_col] = ", ".join(dict.fromkeys(values))
    return info


def run_on_schema(schema: str) -> pd.DataFrame:
    conn = connect(schema)
    try:
        cur = conn.cursor()
        info = college_info(cur, schema)
        cur.execute(QUERY)
        df = pd.DataFrame(cur.fetchall(), columns=cur.column_names)
        cur.close()
    finally:
        conn.close()

    df.insert(0, "schema", schema)
    for i, (col, val) in enumerate(info.items(), start=1):
        df.insert(i, col, val)
    return df


def style_sheet(ws, fill_hex: str = "1F4E78"):
    header_font = Font(name="Arial", bold=True, color="FFFFFF")
    fill = PatternFill("solid", start_color=fill_hex)
    body_font = Font(name="Arial")
    for row in ws.iter_rows():
        for cell in row:
            cell.font = body_font
    for cell in ws[1]:
        cell.font = header_font
        cell.fill = fill
    ws.freeze_panes = "A2"
    for i, col in enumerate(ws.columns, start=1):
        width = max(len(str(c.value)) if c.value is not None else 0 for c in col)
        ws.column_dimensions[get_column_letter(i)].width = min(max(width + 2, 10), 60)


def main():
    schemas, skipped = list_schemas()
    print(f"Running on {len(schemas)} schemas ({len(skipped)} skipped)...\n")

    frames: dict[str, pd.DataFrame] = {}
    failures: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = {pool.submit(run_on_schema, s): s for s in schemas}
        for i, fut in enumerate(as_completed(futures), 1):
            s = futures[fut]
            try:
                frames[s] = fut.result()
                print(f"[{i}/{len(schemas)}] {s}: {len(frames[s])} months")
            except Exception as exc:
                failures[s] = str(exc)
                print(f"[{i}/{len(schemas)}] {s}: FAILED - {exc}")

    # Keep schema order alphabetical; months stay in the query's date order.
    non_empty = [frames[s] for s in sorted(frames) if not frames[s].empty]
    result = pd.concat(non_empty, ignore_index=True) if non_empty else pd.DataFrame()

    log = [{"schema": s, "status": "OK", "rows": len(frames[s]), "note": ""} for s in frames]
    log += [{"schema": s, "status": "FAILED", "rows": 0, "note": e} for s, e in failures.items()]
    log += [{"schema": s, "status": "SKIPPED", "rows": 0, "note": r} for s, r in skipped.items()]
    log_df = pd.DataFrame(log).sort_values("schema")

    OUTPUT_DIR.mkdir(exist_ok=True)
    out_path = OUTPUT_DIR / f"monthly_active_users_all_schemas_{datetime.now():%Y%m%d_%H%M%S}.xlsx"
    with pd.ExcelWriter(out_path, engine="openpyxl") as writer:
        result.to_excel(writer, sheet_name="Monthly Active Users", index=False)
        log_df.to_excel(writer, sheet_name="Run Log", index=False)
        style_sheet(writer.sheets["Monthly Active Users"])
        style_sheet(writer.sheets["Run Log"], "C00000" if failures else "1F4E78")

    print(f"\nOK: {len(frames)} | Failed: {len(failures)} | Skipped: {len(skipped)} | Rows: {len(result)}")
    print(f"Saved to: {out_path}")


if __name__ == "__main__":
    main()
