"""
Consolidated IA Sheet (Final IA marks) PDF generator.

Input CSV - either of these two shapes is auto-detected:

  1) WIDE  (one row per student, one column per course code)
       usn, student_name, 22BB31, 22NS39, 22PE39, ...

  2) LONG  (one row per student per course - typical SQL output)
       usn, student_name, course_code, marks

Optional columns (either shape): stream, department, semester, section,
college. When present, one PDF is generated per
(stream, department, semester, section) group and the header is filled
from the data. When a column is absent or empty, that header line is left blank.

Blank / missing marks are printed as "-".
"""

import os
import re
from xml.sax.saxutils import escape
from datetime import datetime

import pandas as pd
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas
from reportlab.platypus import (
    KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
)

# ------------------------------------------------------------------
# CONFIG - edit these
# ------------------------------------------------------------------
INPUT_CSV = r"C:\Users\suraj\Downloads\sqllab_untitled_query_2_20261221T125129.csv"
OUTPUT_FOLDER = r"C:\Users\suraj\Downloads\Consolidated IA Sheets"

DEFAULT_COLLEGE = "Kishkinda University, Siruguppa Road, near Sindhigeri, off 28 Kms, Hagalur, Karnataka 583120"
REPORT_TITLE = "Final IA marks"

# Fixed course column order (optional). Leave empty to keep the CSV order.
COURSE_ORDER = []  # e.g. ["22BB31", "22NS39", "22PE39", ...]

# ------------------------------------------------------------------
# Column aliases (matched case-insensitively, spaces/dots/underscores ignored)
# ------------------------------------------------------------------
ALIASES = {
    "usn": ["usn", "usnno", "usnnumber", "regno", "registerno", "rollno", "registrationnumber"],
    "name": ["studentname", "name", "student"],
    "course": ["coursecode", "subjectcode", "course", "subject", "code"],
    "marks": ["marks", "cwamarks", "iamark", "cwa", "iamarks", "finalia", "finaliamarks", "score", "total", "mark"],
    "stream": ["stream", "programme", "program", "programmename"],
    "department": ["department", "dept", "branch"],
    "semester": ["semester", "sem", "term"],
    "section": ["section", "sec"],
    "college": ["college", "institute", "institution", "collegename"],
    "maxmarks": ["maxmarks", "maximummarks", "maxmark", "outof"],
}
SKIP_COLS = {"slno", "sno", "serialno", "signatureofstudent", "signature"}
GROUP_KEYS = ["stream", "department", "semester", "section"]

PAGE = landscape(A4)
MARGIN_X = 10 * mm
FONT = "Helvetica"
FONT_B = "Helvetica-Bold"
FS = 9  # table font size
MIN_FS = 6  # smallest font used when a section has many courses


def norm(s):
    return re.sub(r"[\s._\-]+", "", str(s)).lower()


def map_columns(df):
    """Return {role: actual_column_name} for every recognised column."""
    found = {}
    normed = {norm(c): c for c in df.columns}
    for role, names in ALIASES.items():
        for n in names:
            if n in normed:
                found[role] = normed[n]
                break
    return found


def fmt_mark(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "-"
    s = str(v).strip()
    if s == "" or s.lower() in ("nan", "none", "null"):
        return "-"
    try:
        float(s)
    except ValueError:
        return s  # e.g. "AB"
    # Keep the exact value from the CSV; only drop trailing zeros (12.50 -> 12.5, 7.0 -> 7)
    if "." in s and "e" not in s.lower():
        s = s.rstrip("0").rstrip(".")
    return s


def to_wide(df, cols):
    """Normalise input into: usn, name, [group cols], course columns..."""
    usn_c, name_c = cols["usn"], cols["name"]
    group_cols = [cols[k] for k in GROUP_KEYS + ["college"] if k in cols]
    id_cols = [usn_c, name_c] + group_cols
    max_marks = {}

    if "course" in cols and "marks" in cols:  # LONG format
        df = df.copy()
        df["_order"] = range(len(df))
        course_c, marks_c = cols["course"], cols["marks"]
        df[course_c] = df[course_c].astype(str).str.strip()
        courses = list(dict.fromkeys(df[course_c]))
        if "maxmarks" in cols:  # {(group key...): {course: max}} - first non-blank per section
            gk = [cols[k] for k in GROUP_KEYS if k in cols]
            for _, r in df.iterrows():
                v = fmt_mark(r[cols["maxmarks"]])
                if v != "-":
                    max_marks.setdefault(tuple(r[c] for c in gk), {}).setdefault(r[course_c], v)
        students = df.groupby(id_cols, sort=False, dropna=False)["_order"].min().reset_index()
        group_by = [usn_c] + [cols[k] for k in GROUP_KEYS if k in cols]
        piv = (df.drop_duplicates(group_by + [course_c])
                 .set_index(group_by + [course_c])[marks_c]
                 .unstack(course_c)
                 .reindex(columns=courses)
                 .reset_index())
        piv.columns.name = None
        wide = students.merge(piv, on=group_by, how="left").sort_values("_order")
        wide = wide.drop(columns="_order")
    else:  # WIDE format
        courses = [c for c in df.columns
                   if c not in id_cols and norm(c) not in SKIP_COLS
                   and c != cols.get("maxmarks")]
        wide = df[id_cols + courses].copy()

    if COURSE_ORDER:
        courses = [c for c in COURSE_ORDER if c in courses] + \
                  [c for c in courses if c not in COURSE_ORDER]
    return wide, courses, max_marks


class NumberedCanvas(canvas.Canvas):
    """Adds 'Page X of Y' at the bottom-centre of every page."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._saved = []

    def showPage(self):
        self._saved.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._saved)
        for state in self._saved:
            self.__dict__.update(state)
            self.setFont(FONT, 9)
            self.drawCentredString(PAGE[0] / 2, 12 * mm,
                                   f"Page {self._pageNumber} of {total}")
            super().showPage()
        super().save()


def build_pdf(wide, courses, cols, header, out_path, max_marks=None):
    max_marks = max_marks or {}
    usn_c, name_c = cols["usn"], cols["name"]

    s_title = ParagraphStyle("t", fontName=FONT_B, fontSize=10, alignment=1, leading=14)
    s_info = ParagraphStyle("i", fontName=FONT, fontSize=10, leading=18)
    s_foot = ParagraphStyle("f", fontName=FONT, fontSize=9, leading=16)
    s_college = ParagraphStyle("cn", fontName=FONT_B, fontSize=13, alignment=1, leading=17)
    s_addr = ParagraphStyle("ca", fontName=FONT, fontSize=8, alignment=1, leading=11)

    # College name on the first line, address (text after the first comma) below it
    college_name, _, college_addr = str(header["college"]).partition(",")
    college_name, college_addr = college_name.strip(), college_addr.strip()

    # ---------- column widths (shrink font until all courses fit) ----------
    usable = PAGE[0] - 2 * MARGIN_X
    usns = wide[usn_c].astype(str).tolist() + ["USN No."]
    names = wide[name_c].astype(str).tolist() + ["Student Name"]
    fs = FS
    while True:
        scale = fs / FS
        w_sl = 11 * mm * scale
        w_sig = 27 * mm * scale
        w_usn = max(stringWidth(u, FONT, fs) for u in usns) + 4
        w_course_min = max([stringWidth(c, FONT_B, fs) + 6 for c in courses] + [10 * mm * scale])
        w_name_min = 45 * mm * scale
        remaining = usable - w_sl - w_usn - w_sig
        if remaining - w_course_min * len(courses) >= w_name_min or fs <= MIN_FS:
            break
        fs -= 0.5
    w_name_need = max(stringWidth(n, FONT, fs) for n in names) + 6
    w_course_cap = max(w_course_min + 4 * mm * scale, 15 * mm * scale)
    w_name = max(w_name_need, remaining - w_course_cap * len(courses))
    w_name = min(w_name, max(w_name_min, remaining - w_course_min * len(courses)))
    w_course = (remaining - w_name) / max(len(courses), 1)
    if w_course < w_course_min:  # still too many courses even at MIN_FS
        w_course = w_course_min
        w_name = max(30 * mm * scale, remaining - w_course * len(courses))

    s_cell = ParagraphStyle("c", fontName=FONT, fontSize=fs, leading=fs + 1)
    s_head = ParagraphStyle("h", fontName=FONT_B, fontSize=fs, leading=fs + 1, alignment=1)
    col_widths = [w_sl, w_usn, w_name] + [w_course] * len(courses) + [w_sig]

    # ---------- table data ----------
    head = [Paragraph("Sl No", s_head), Paragraph("USN No.", s_head),
            Paragraph("Student Name", ParagraphStyle("hl", parent=s_head, alignment=0))] + \
           [Paragraph(escape(c) + (f"<br/>({escape(max_marks[c])})" if c in max_marks else ""), s_head)
            for c in courses] + \
           [Paragraph("Signature of<br/>student", s_head)]
    data = [head]
    for i, (_, r) in enumerate(wide.iterrows(), start=1):
        name = str(r[name_c]).strip()
        name_cell = Paragraph(name, s_cell) if stringWidth(name, FONT, fs) > w_name - 6 else name
        data.append([str(i), str(r[usn_c]).strip(), name_cell] +
                    [fmt_mark(r[c]) for c in courses] + [""])
    data.append(["Signature of Staff", "", ""] + [""] * len(courses) + [""])
    n = len(data)

    ncols = len(col_widths)
    tbl = Table(data, colWidths=col_widths, repeatRows=1)
    tbl.setStyle(TableStyle([
        ("FONT", (0, 0), (-1, -1), FONT, fs),
        ("GRID", (0, 0), (-1, -1), 0.6, colors.black),
        ("VALIGN", (0, 0), (-1, 0), "BOTTOM"),
        ("VALIGN", (0, 1), (-1, -1), "MIDDLE"),
        ("ALIGN", (0, 1), (0, -1), "CENTER"),        # Sl No
        ("ALIGN", (3, 1), (ncols - 1, -1), "CENTER"),  # marks
        ("TOPPADDING", (0, 1), (-1, -1), 1.5),
        ("BOTTOMPADDING", (0, 1), (-1, -1), 2.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 2),
        ("RIGHTPADDING", (0, 0), (-1, -1), 2),
        # Signature of Staff row
        ("SPAN", (0, n - 1), (2, n - 1)),
        ("ALIGN", (0, n - 1), (2, n - 1), "CENTER"),
    ]))

    # ---------- page header (first page only) ----------
    story = [
        Spacer(1, 6 * mm),
        Paragraph(escape(college_name), s_college),
        *([Paragraph(escape(college_addr), s_addr)] if college_addr else []),
        Spacer(1, 1.5 * mm),
        Paragraph(REPORT_TITLE, s_title),
        Spacer(1, 3 * mm),
        Paragraph(f"<b>Stream:</b> {escape(header['stream'])}", s_info),
        Paragraph(f"<b>Department:</b> {escape(header['department'])}", s_info),
        Paragraph(f"<b>Semester:</b> {escape(header['semester'])}", s_info),
        Paragraph(f"<b>Section:</b> {escape(header['section'])}", s_info),
        tbl,
    ]

    # ---------- footer block (after table) ----------
    sig = Table([["Signature of Dean", "Signature of Chairperson"]],
                colWidths=[usable / 2, usable / 2])
    sig.setStyle(TableStyle([
        ("FONT", (0, 0), (-1, -1), FONT, 9),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
    ]))
    story.append(KeepTogether([
        Spacer(1, 18 * mm), sig, Spacer(1, 10 * mm),
        Paragraph("Generated On " + datetime.now().strftime("%d-%m-%Y %H:%M:%S"), s_foot),
    ]))

    doc = SimpleDocTemplate(out_path, pagesize=PAGE,
                            leftMargin=MARGIN_X, rightMargin=MARGIN_X,
                            topMargin=15 * mm, bottomMargin=25 * mm,
                            title=f"{REPORT_TITLE} - {header['semester']} {header['section']}")
    doc.build(story, canvasmaker=NumberedCanvas)


def safe_name(s):
    return re.sub(r'[\\/:*?"<>|]+', "_", str(s)).strip().rstrip(". ") or "NA"


def label(value, prefix):
    """'3' -> 'Semester 3', 'A' -> 'Section A'; longer values are kept as-is."""
    v = str(value).strip()
    if len(v) > 3 or v.lower().startswith(prefix.lower()):
        return v
    return f"{prefix} {v}"


def main():
    df = pd.read_csv(INPUT_CSV, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    df.columns = [c.strip() for c in df.columns]
    cols = map_columns(df)
    missing = [r for r in ("usn", "name") if r not in cols]
    if missing:
        raise SystemExit(f"CSV is missing required column(s): {missing}. Found: {list(df.columns)}")

    wide, courses, max_marks = to_wide(df, cols)
    if not courses:
        raise SystemExit("No course/mark columns found in the CSV.")
    os.makedirs(OUTPUT_FOLDER, exist_ok=True)

    group_cols = [cols[k] for k in GROUP_KEYS if k in cols]
    groups = wide.groupby(group_cols, sort=False, dropna=False) if group_cols else [((), wide)]

    used_paths = set()

    for key, g in groups:
        key = key if isinstance(key, tuple) else (key,)
        vals = dict(zip([k for k in GROUP_KEYS if k in cols], key))
        header = {
            "college": (g[cols["college"]].iloc[0] if "college" in cols else "") or DEFAULT_COLLEGE,
            "stream": vals.get("stream") or "",
            "department": vals.get("department") or "",
            "semester": label(vals["semester"], "Semester") if vals.get("semester") else "",
            "section": label(vals["section"], "Section") if vals.get("section") else "",
        }
        # Drop courses that nobody in this group has marks for
        g_courses = [c for c in courses if g[c].map(fmt_mark).ne("-").any()] or courses

        # OUTPUT_FOLDER / <Department> / <Programme> / <Section> / <Section>.pdf
        section = vals.get("section") or "Consolidated_IA_Sheet"
        folder = os.path.join(OUTPUT_FOLDER, *[safe_name(vals[k]) for k in
                                               ("department", "stream", "section") if vals.get(k)])
        fname = safe_name(section)
        out_path = os.path.join(folder, fname + ".pdf")
        if out_path in used_paths:  # same section in another semester -> keep both
            fname += "_" + safe_name(vals.get("semester") or len(used_paths))
            out_path = os.path.join(folder, fname + ".pdf")
        used_paths.add(out_path)
        os.makedirs(folder, exist_ok=True)
        build_pdf(g.reset_index(drop=True), g_courses, cols, header, out_path,
                  max_marks.get(key, {}))
        print(f"Created: {out_path}  ({len(g)} students, {len(g_courses)} courses)")


if __name__ == "__main__":
    main()
