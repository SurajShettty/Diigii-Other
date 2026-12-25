"""
Average or Maximum Daily Active Users per month, by User Type - run across every schema on one MySQL server
and save all results in a single Excel sheet with college_id / college_url /
college_name columns.

Fill in DB_CONFIG below, then run:
    python avg_daily_active_users_by_user_type_all_schemas.py        (asks avg or max)
    python avg_daily_active_users_by_user_type_all_schemas.py avg
    python avg_daily_active_users_by_user_type_all_schemas.py max
"""

from __future__ import annotations

import argparse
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

# {func} / {metric} are filled in from METRICS by build_query().
QUERY = """
SELECT
    YEAR(logged_date)                              AS `year`,
    MONTH(logged_date)                             AS `month_no`,
    DATE_FORMAT(MIN(logged_date), '%b %Y')         AS `month`,
    COUNT(*)                                       AS days_logged,
    ROUND({func}(student_user_count))              AS {metric}_student_users,
    ROUND({func}(faculty_user_count))              AS {metric}_faculty_users,
    ROUND({func}(staff_user_count))                AS {metric}_staff_users,
    ROUND({func}(alumni_user_count))               AS {metric}_alumni_users,
    ROUND({func}(prospective_student_user_count))  AS {metric}_prospective_student_users,
    ROUND({func}(parent_user_count))               AS {metric}_parent_users
FROM active_users_log
GROUP BY YEAR(logged_date), MONTH(logged_date)
ORDER BY YEAR(logged_date), MONTH(logged_date)
"""

# Choice -> (SQL function, label used in the sheet name).
METRICS = {"avg": ("AVG", "Avg"), "max": ("MAX", "Max")}

REQUIRED_TABLES = ("active_users_log",)
# Output column -> column in each schema's `college` table.
COLLEGE_COLUMNS = {
    "college_id": "college_id",
    "college_url": "cp_url",
    "college_name": "college_name",
}
# -----------------------------------------------------------------------------


def choose_metric() -> str:
    """Metric from the command line, or ask for it (Enter = avg)."""
    parser = argparse.ArgumentParser(description="Daily active users per month, by user type.")
    parser.add_argument("metric", nargs="?", type=str.lower, choices=list(METRICS),
                        help="monthly average or maximum of the daily counts")
    metric = parser.parse_args().metric
    while metric is None:
        answer = input("Metric - avg or max [avg]: ").strip().lower() or "avg"
        if answer in METRICS:
            metric = answer
        else:
            print("Please enter 'avg' or 'max'.")
    return metric


def build_query(metric: str) -> str:
    return QUERY.format(func=METRICS[metric][0], metric=metric)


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
            "WHERE table_name IN (%s, 'college')", REQUIRED_TABLES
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


def run_on_schema(schema: str, query: str) -> pd.DataFrame:
    conn = connect(schema)
    try:
        cur = conn.cursor()
        info = college_info(cur, schema)
        cur.execute(query)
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
    metric = choose_metric()
    query = build_query(metric)
    sheet_name = f"{METRICS[metric][1]} Daily Active Users"

    schemas, skipped = list_schemas()
    print(f"Running {metric} on {len(schemas)} schemas ({len(skipped)} skipped)...\n")

    frames: dict[str, pd.DataFrame] = {}
    failures: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = {pool.submit(run_on_schema, s, query): s for s in schemas}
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
    out_path = OUTPUT_DIR / f"{metric}_daily_active_users_all_schemas_{datetime.now():%Y%m%d_%H%M%S}.xlsx"
    with pd.ExcelWriter(out_path, engine="openpyxl") as writer:
        result.to_excel(writer, sheet_name=sheet_name, index=False)
        log_df.to_excel(writer, sheet_name="Run Log", index=False)
        style_sheet(writer.sheets[sheet_name])
        style_sheet(writer.sheets["Run Log"], "C00000" if failures else "1F4E78")

    print(f"\nOK: {len(frames)} | Failed: {len(failures)} | Skipped: {len(skipped)} | Rows: {len(result)}")
    print(f"Saved to: {out_path}")


if __name__ == "__main__":
    main()
