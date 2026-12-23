import pandas as pd
import numpy as np
import xlsxwriter
import gspread as gs
from datetime import date
import datetime
from openpyxl import load_workbook
from openpyxl.styles import Font
import datetime
from pathlib import Path
import requests
import json
import warnings
from pathlib import Path
import os
import shutil
import sys
import re


def _sanitize_filename(name, replacement=' '):
    """Strip/replace characters that are illegal in Windows file/folder names."""
    if name is None:
        return ''
    name = str(name).strip()
    # Windows reserved characters
    name = re.sub(r'[<>:"/\\|?*]', replacement, name)
    # remove trailing dots/spaces which are also illegal on Windows
    name = name.rstrip('. ')
    # avoid reserved device names by appending an underscore if needed
    reserved = {'CON', 'PRN', 'AUX', 'NUL', 'COM1', 'COM2', 'COM3', 'COM4', 'COM5',
                'COM6', 'COM7', 'COM8', 'COM9', 'LPT1', 'LPT2', 'LPT3', 'LPT4',
                'LPT5', 'LPT6', 'LPT7', 'LPT8', 'LPT9'}
    base = name.split('.')[0].upper()
    if base in reserved:
        name = name + '_'
    return name


def number_to_alphabet(n):
    if n <= 0:
        return "Invalid input"

    result = ""
    while n > 0:
        remainder = (n - 1) % 26  # Calculate remainder to determine letter
        result = chr(remainder + ord('a')) + result  # Convert to letter and prepend to result
        n = (n - 1) // 26  # Update n for the next iteration

    return result


def compare_regular_backlog(rows):
    if str(rows.to_dict()['term_name_backlog']) == 'nan':
        rows['grade'] = rows['grade_regular']
        rows['grade_point'] = rows['grade_point_regular']
        rows['total'] = rows['total_regular']
        rows['internal_marks'] = rows['internal_marks_regular']
        rows['external_marks'] = rows['external_marks_regular']
        rows['internal_moderation_marks'] = rows['internal_moderation_marks_regular']
        rows['internal_revaluation_marks'] = rows['internal_revaluation_marks_regular']
        rows['external_moderation_marks'] = rows['external_moderation_marks_regular']
        rows['external_revaluation_marks'] = rows['external_revaluation_marks_regular']
        rows['final_exam_moderation_marks'] = rows['final_exam_moderation_marks_regular']
        rows['max_internal_marks'] = rows['max_internal_marks_regular']
        rows['max_external_marks'] = rows['max_external_marks_regular']
        rows['is_failed'] = rows['is_failed_regular']
        rows['term_name'] = '-'
        rows['unit_point'] = rows['unit_point_regular']
        rows['earned_credit'] = rows['earned_credit_regular']
    else:
        rows['grade'] = rows['grade_backlog']
        rows['grade_point'] = rows['grade_point_backlog']
        rows['total'] = rows['total_backlog']
        rows['internal_marks'] = rows['internal_marks_backlog']
        rows['external_marks'] = rows['external_marks_backlog']
        rows['internal_moderation_marks'] = rows['internal_moderation_marks_backlog']
        rows['internal_revaluation_marks'] = rows['internal_revaluation_marks_backlog']
        rows['external_moderation_marks'] = rows['external_moderation_marks_backlog']
        rows['external_revaluation_marks'] = rows['external_revaluation_marks_backlog']
        rows['final_exam_moderation_marks'] = rows['final_exam_moderation_marks_backlog']
        rows['max_internal_marks'] = rows['max_internal_marks_backlog']
        rows['max_external_marks'] = rows['max_external_marks_backlog']
        rows['is_failed'] = rows['is_failed_backlog']
        rows['term_name'] = 'Backlog (' + str(rows.to_dict()['term_name_backlog']) + ')'
        rows['unit_point'] = rows['unit_point_backlog']
        rows['earned_credit'] = rows['earned_credit_backlog']

    rows['cgpa'] = rows['cgpa_regular']
    rows['sgpa'] = rows['sgpa_regular']
    return rows


# ============================================================================
# INPUT — the report reads two CSVs, exported (e.g. from Superset SQL Lab) from
# the queries run on the tenant schema:
#   EXAM_DETAILS_CSV <- tabulation_exam_details.sql
#                       one row per (student, term course, examination)
#   USER_DETAILS_CSV <- tabulation_user_details.sql
#                       one row per student
# They are joined on exam_details.student_ukid = user_details.ukid.
# ============================================================================

# Update these paths before each run.
EXAM_DETAILS_CSV = r"C:\\Users\\suraj\\Downloads\\exam_details_148_gdgu.csv"
USER_DETAILS_CSV = r"C:\\Users\\suraj\\Downloads\\user_details_gdgu.csv"
# Reports are written to OUTPUT_PATH\<INSTANCE> TR Reports\<Term>\<Programme>-<Batch>.xlsx
OUTPUT_PATH = r"C:\\Users\\suraj\\Downloads\\GDGU TR Report Outputs"

EXAM_COLUMNS = [
    'student_ukid', 'enrollment_type', 'course_code', 'course_name', 'course_credits',
    'term_course_id', 'examination_id', 'term_name', 'term_start_year', 'term_sequence',
    'examination_name', 'total', 'grade', 'grade_point', 'internal_marks', 'external_marks',
    'internal_moderation_marks', 'external_moderation_marks',
    'internal_revaluation_marks', 'external_revaluation_marks',
    'final_exam_moderation_marks', 'is_failed', 'earned_credit', 'unit_point', 'cgpa', 'sgpa',
]

USER_COLUMNS = [
    'ukid', 'registration_id', 'application_number', 'year_of_joining', 'programme_name',
    'department_name', 'father_name', 'mother_name', 'student_name', 'current_semester',
    'current_year', 'gender',
]

NUMERIC_COLUMNS = [
    'total', 'grade_point', 'course_credits', 'earned_credit', 'unit_point',
    'internal_marks', 'external_marks', 'final_exam_moderation_marks',
    'internal_moderation_marks', 'external_moderation_marks',
    'internal_revaluation_marks', 'external_revaluation_marks', 'cgpa', 'sgpa',
    'term_start_year', 'term_sequence',
]


def _read_csv(csv_path, required, label):
    """Read a query CSV as text (ids keep leading zeros) and check its columns."""
    csv_path = str(csv_path).strip().strip('"').strip("'")
    if not os.path.isfile(csv_path):
        raise SystemExit(f'{label} CSV not found: {csv_path}')
    # Superset exports UTF-8; a CSV re-saved in Excel is usually Windows-1252
    # (e.g. byte 0x96 = en dash), so fall back to that.
    try:
        df = pd.read_csv(csv_path, dtype=str, encoding='utf-8-sig')
    except UnicodeDecodeError:
        print(f'{label} CSV is not UTF-8; reading it as Windows-1252.')
        df = pd.read_csv(csv_path, dtype=str, encoding='cp1252')
    df.columns = [c.strip() for c in df.columns]
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise SystemExit(f'{label} CSV is missing required column(s): {missing}\n'
                         f'Found: {list(df.columns)}')
    return df


def load_exam_details(csv_path):
    df = _read_csv(csv_path, EXAM_COLUMNS, 'Exam details')
    df = df.dropna(subset=['student_ukid', 'course_code'])
    if df.empty:
        raise SystemExit('The exam details CSV has no rows.')
    df['student_ukid'] = pd.to_numeric(df['student_ukid'], errors='coerce').astype('Int64')
    df['enrollment_type'] = df['enrollment_type'].str.strip().str.upper()
    df['is_failed'] = df['is_failed'].str.strip().str.lower()
    for col in NUMERIC_COLUMNS:
        df[col] = pd.to_numeric(df[col], errors='coerce')
    # columns the report references but that the query doesn't source
    df['max_internal_marks'] = np.nan
    df['max_external_marks'] = np.nan
    return df.drop_duplicates(
        subset=['student_ukid', 'enrollment_type', 'term_course_id', 'examination_id'])


def load_user_details(csv_path):
    df = _read_csv(csv_path, USER_COLUMNS, 'User details')
    df = df.dropna(subset=['ukid'])
    df['ukid'] = pd.to_numeric(df['ukid'], errors='coerce').astype('Int64')
    return df[USER_COLUMNS].drop_duplicates(subset=['ukid'])


def load_tr_data(exam_csv, user_csv):
    """Join exam details with student details into the frame the report expects."""
    exam = load_exam_details(exam_csv)
    users = load_user_details(user_csv)
    data = pd.merge(exam, users, left_on='student_ukid', right_on='ukid', how='inner')
    unmatched = exam.loc[~exam['student_ukid'].isin(users['ukid']), 'student_ukid'].nunique()
    if unmatched:
        print(f'Warning: {unmatched} student(s) in exam details have no row in user details '
              f'and are left out of the report.')
    if data.empty:
        raise SystemExit('No exam rows matched a student in the user details CSV.')
    return data


def create_course_header(df, frmt):
    df['course_header'] = df.apply(
        lambda r: _sanitize_filename(
            setting['course_header'].format(course_code=r['course_code'], course_name=r['course_name'],
                                            course_credits=r['course_credits']), replacement='-'), axis=1)
    return df


def get_instance_name(url):
    req_url = "https://" + url + "/rest/service/collegeConfig?url=" + url

    headers = {
        'accept': 'application/json'
    }

    response = requests.request("GET", req_url, headers=headers, data={})
    if response.status_code == 200:
        return json.loads(response.text)['name']
    else:
        return None


def get_col_widths(dataframe):
    # First we find the maximum length of the index column
    idx_max = max([len(str(s)) for s in dataframe.index.values] + [len(str(dataframe.index.name))])
    # Then, we concatenate this to the max of the lengths of column name and its values for each column, left to right
    return [idx_max] + [max([len(str(s)) for s in dataframe[col].values] + [len(col)]) for col in dataframe.columns]


if __name__ == '__main__':
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        instance = str(input('Enter complete instance url:\n')) + '.digiicampus.com'

        output_folder_name = _sanitize_filename(instance.split('.')[0].upper() + ' TR Reports')
        instance_name = get_instance_name(instance)
        print(instance_name)

        # Data comes from the two CSV exports (already scoped to the term /
        # programme ids set in the queries).
        data = load_tr_data(EXAM_DETAILS_CSV, USER_DETAILS_CSV)
        print(f'Loaded {len(data)} rows for {data["ukid"].nunique()} students')

        setting = {
            'basic_details': {
                'registration_id': True,
                'student_name': True,
                'application_number': False,
                'year_of_joining': False,
                'programme_name': False,
                'department_name': False,
                'father_name': False,
                'mother_name': False,
                'current_semester': False,
                'current_year': False,
                'gender': False
            },
            'course_header': '{course_name}({course_code})[Credit- {course_credits}]',
            'course_values': {
                'internal_marks': True,
                'internal_moderation_marks': True,
                'internal_revaluation_marks': False,
                'external_marks': True,
                'external_moderation_marks': True,
                'external_revaluation_marks': False,
                'final_exam_moderation_marks': True,
                'total': True,
                'grade': True,
                'grade_point': True,
                'course_credits': True,
                'earned_credit': True,
                'is_failed': True,
                'unit_point': True,
                'term_name': True  # shows "Backlog (<term>)" tag when the course was cleared/attempted as a backlog; "-" otherwise
            },
            'summary': {
                'sgpa': True,
                'cgpa': True,
                'total_marks': True,
                'total_grade': True,
                'total_credit': True,
                'total_earned_credit': True,
                'total_unit_point': True,
                'failed_subject_count': True,
                'remarks_pass_fail': True
            },
            'header': {
                'report_header_font_size': 20,  # DEFAULT: 14
                'report_header_alignment': 'center',  # left/center, DEFAULT: left
            },
            'footer': {
                'report_header_font_size': 14,
                'row1': ['Prepared By/Checked By', 'HOD/Dean', 'Controller Of Examinations'],  # left, middle, right
                'row2': ['Registrar', 'Pro Vice-Chancellor', 'Vice Chancellor'],  # left, middle, right
            }
        }

        # Data is already scoped to the requested term id(s); generate for every
        # home term present in the fetched data.
        termForReport = 'NA'

        data = data.sort_values(['ukid', 'course_code', 'term_start_year', 'term_sequence'])

        # create col for course_header to be used for pivot
        data = create_course_header(data, setting['course_header'])

        # prepare data for final processing
        regular_data = data[data['enrollment_type'] == 'REGULAR'].groupby(
            ['ukid', 'course_code', 'term_name']).first().reset_index()
        backlog_data = data[data['enrollment_type'] == 'BACKLOG'].groupby(['ukid', 'course_code']).last().reset_index()
        final_data = pd.merge(regular_data, backlog_data, how='left', on=['ukid', 'course_code'])

        final_data = final_data[
            ['ukid', 'registration_id_x', 'application_number_x', 'year_of_joining_x', 'programme_name_x',
             'department_name_x', 'father_name_x', 'mother_name_x', 'student_name_x', 'current_semester_x',
             'current_year_x', 'gender_x', 'course_code', 'course_name_x', 'course_credits_x', 'course_header_x',
             'term_start_year_x', 'term_sequence_x',
             'term_name_x', 'examination_name_x', 'grade_x', 'grade_point_x', 'total_x', 'internal_marks_x',
             'internal_moderation_marks_x', 'internal_revaluation_marks_x', 'external_marks_x',
             'external_moderation_marks_x',
             'external_revaluation_marks_x', 'final_exam_moderation_marks_x', 'max_internal_marks_x',
             'max_external_marks_x', 'is_failed_x', 'cgpa_x', 'sgpa_x', 'earned_credit_x',
             'unit_point_x', 'term_name_y', 'examination_name_y', 'grade_y', 'grade_point_y', 'total_y',
             'internal_marks_y', 'internal_moderation_marks_y', 'internal_revaluation_marks_y', 'external_marks_y',
             'external_moderation_marks_y',
             'final_exam_moderation_marks_y', 'external_revaluation_marks_y', 'max_internal_marks_y',
             'max_external_marks_y', 'term_start_year_y', 'term_sequence_y', 'term_name_y',
             'is_failed_y', 'cgpa_y', 'sgpa_y', 'earned_credit_y', 'unit_point_y']]
        final_data.columns = ['ukid', 'registration_id', 'application_number',
                              'year_of_joining', 'programme_name', 'department_name',
                              'father_name', 'mother_name', 'student_name',
                              'current_semester', 'current_year', 'gender', 'course_code',
                              'course_name', 'course_credits', 'course_header', 'term_start_year', 'term_sequence',
                              'term_name_regular', 'examination_name_regular', 'grade_regular', 'grade_point_regular',
                              'total_regular', 'internal_marks_regular', 'internal_moderation_marks_regular',
                              'internal_revaluation_marks_regular', 'external_marks_regular',
                              'external_moderation_marks_regular', 'external_revaluation_marks_regular',
                              'final_exam_moderation_marks_regular',
                              'max_internal_marks_regular', 'max_external_marks_regular',
                              'is_failed_regular', 'cgpa_regular', 'sgpa_regular', 'earned_credit_regular',
                              'unit_point_regular',
                              'term_name_backlog', 'examination_name_backlog', 'grade_backlog', 'grade_point_backlog',
                              'total_backlog',
                              'internal_marks_backlog', 'internal_moderation_marks_backlog',
                              'internal_revaluation_marks_backlog', 'external_marks_backlog',
                              'external_moderation_marks_backlog', 'external_revaluation_marks_backlog',
                              'final_exam_moderation_marks_backlog', 'max_internal_marks_backlog',
                              'max_external_marks_backlog', 'term_start_year_backlog', 'term_sequence_backlog',
                              'term_name_backlog', 'is_failed_backlog', 'cgpa_backlog', 'sgpa_backlog',
                              'earned_credit_backlog', 'unit_point_backlog']

        final_data[['grade', 'grade_point', 'marks', 'internal_marks', 'internal_moderation_marks',
                    'internal_revaluation_marks', 'external_marks',
                    'external_moderation_marks', 'external_revaluation_marks', 'final_exam_moderation_marks',
                    'max_internal_marks', 'max_external_marks', 'is_failed', 'cgpa',
                    'sgpa', 'earned_credit', 'unit_point', 'term_name']] = ''

        final_data = final_data.apply(compare_regular_backlog, axis=1)

        # check if directories exist or create
        downloads_path = OUTPUT_PATH
        if not os.path.exists(downloads_path + "\\" + output_folder_name):
            os.makedirs(downloads_path + "\\" + output_folder_name)

        # creating iterator based on prog batch and term
        itr = final_data[['programme_name', 'year_of_joining', 'term_name_regular']].drop_duplicates()
        if termForReport != 'NA':
            itr = itr[itr['term_name_regular'] == termForReport]
            term_list = itr['term_name_regular'].drop_duplicates().to_list()
        else:
            term_list = final_data['term_name_regular'].drop_duplicates().to_list()

        for x in term_list:
            # folders are named with illegal characters replaced; use the same
            # sanitized name for both the existence check and (re)creation.
            term_dir = downloads_path + "\\" + output_folder_name + '\\' + _sanitize_filename(x)
            if os.path.exists(term_dir):
                shutil.rmtree(term_dir, ignore_errors=True)
            os.makedirs(term_dir)

        # breakpoint()
        for index, row in itr.iterrows():
            print(row['term_name_regular'] + ' | ' + row['programme_name'] + ' | ' + str(row['year_of_joining']))
            try:
                temp = final_data[(final_data['programme_name'] == row['programme_name']) &
                                  (final_data['year_of_joining'] == row['year_of_joining']) &
                                  (final_data['term_name_regular'] == row['term_name_regular'])]

                indexCols = [idx for idx in setting['basic_details'].keys() if setting['basic_details'][idx] is True]
                valueCols = [idx for idx in setting['course_values'].keys() if setting['course_values'][idx] is True]
                pivot = temp.pivot(index=['ukid'] + indexCols + ['sgpa', 'cgpa'],
                                   values=valueCols,
                                   columns=['course_header']).swaplevel(0, 1, axis=1).sort_index(axis=1)

                # re-arrage the columns in pivot
                pointer = 0
                newColHead = []
                for course, aggr in pivot.columns:
                    newColHead.append((course, list(valueCols)[pointer]))
                    if pointer + 1 == len(valueCols):
                        pointer = 0
                    else:
                        pointer = pointer + 1

                pivot = pivot[newColHead]
                pivot.reset_index(inplace=True)

                regId = pivot["registration_id"].drop_duplicates().to_list()

                statuslst = []
                totalGrade = []
                totalMarks = []
                totalUnitPoint = []
                totalCredits = []
                earnedCredits = []
                pass_statuslst = []

                for registrationId in regId:
                    ref = temp[temp["registration_id"] == registrationId]
                    pass_status = ""
                    fail_course = 0
                    grades = sum(ref['grade_point'])
                    sumMarks = sum(ref['total'])
                    sumUnitPoint = sum(ref['unit_point'])
                    sumCredits = sum(ref['course_credits'])
                    sumEarnedCredits = sum(ref['earned_credit'])

                    for i, r in ref.iterrows():
                        if r["is_failed"] == "fail":
                            fail_course = 1 + fail_course
                            string = r["course_code"]
                            pass_status = "(" + string + ")" + pass_status

                    pass_statuslst.append(pass_status)
                    statuslst.append(fail_course)
                    totalGrade.append(grades)
                    totalMarks.append(sumMarks)
                    totalUnitPoint.append(sumUnitPoint)
                    totalCredits.append(sumCredits)
                    earnedCredits.append(sumEarnedCredits)

                if setting['summary']['total_marks'] is True:
                    pivot['total_marks'] = totalMarks

                if setting['summary']['total_grade'] is True:
                    pivot["total_grade"] = totalGrade

                if setting['summary']['total_credit'] is True:
                    pivot["total_credit"] = totalCredits

                if setting['summary']['total_earned_credit'] is True:
                    pivot['total_earned_credit'] = earnedCredits

                if setting['summary']['total_unit_point'] is True:
                    pivot["total_unit_point"] = totalUnitPoint

                if setting['summary']['failed_subject_count'] is True:
                    pivot["failed_subject_count"] = statuslst
                    pivot["failed_subject_count"] = pivot["failed_subject_count"].replace([''], '0')

                if setting['summary']['remarks_pass_fail'] is True:
                    pivot['remarks'] = pass_statuslst
                    pivot["remarks"] = pivot["remarks"].replace([''], 'Pass')

                # previous terms summary
                temp2 = final_data[
                    (final_data['programme_name'] == row['programme_name']) & (
                            final_data['year_of_joining'] == row['year_of_joining'])] \
                    .groupby(['ukid', 'term_name_regular', 'term_start_year', 'term_sequence']).agg({
                    'course_credits': 'sum',
                    'earned_credit': 'sum',
                    'unit_point': 'sum'
                }).reset_index()
                temp2['key'] = temp2['term_start_year'].astype(str) + '-' + temp2['term_sequence'].astype(str)
                summary_filter_till_current_sem = temp2[
                    temp2['key'] <= str(temp['term_start_year'].drop_duplicates().to_list()[0]) + '-' + str(
                        temp['term_sequence'].drop_duplicates().to_list()[0])]
                summary_till_current_sem = summary_filter_till_current_sem.sort_values(['key']).groupby(
                    ['ukid']).agg(
                    {'course_credits': 'sum', 'earned_credit': 'sum', 'unit_point': 'sum'})

                # get the start to end term for col name for current sem
                current_term_lst = summary_filter_till_current_sem.sort_values(['key'])[
                    'term_name_regular'].drop_duplicates().to_list()
                if len(current_term_lst) > 1:
                    current_col_head = current_term_lst[0] + ' - ' + current_term_lst[len(current_term_lst) - 1]
                else:
                    current_col_head = current_term_lst[0]

                summary_till_current_sem.columns = [([current_col_head] * len(summary_till_current_sem.columns)),
                                                    summary_till_current_sem.columns]
                summary_till_current_sem = summary_till_current_sem.reset_index()

                # filter data till previous semester
                summary_filter_till_previous_sem = temp2[
                    temp2['key'] < str(temp['term_start_year'].drop_duplicates().to_list()[0]) + '-' + str(
                        temp['term_sequence'].drop_duplicates().to_list()[0])]
                summary_till_previous_sem = summary_filter_till_previous_sem.sort_values(['key']).groupby(
                    ['ukid']).agg(
                    {'course_credits': 'sum', 'earned_credit': 'sum', 'unit_point': 'sum'})

                # get the start to end term for col name for previous sem
                prev_term_lst = summary_filter_till_previous_sem.sort_values(['key'])[
                    'term_name_regular'].drop_duplicates().to_list()
                if len(prev_term_lst) > 0:
                    if len(prev_term_lst) > 1:
                        prev_col_head = prev_term_lst[0] + ' - ' + prev_term_lst[len(prev_term_lst) - 1]
                    elif len(prev_term_lst) == 1:
                        prev_col_head = prev_term_lst[0]

                    summary_till_previous_sem.columns = [([prev_col_head] * len(summary_till_previous_sem.columns)),
                                                         summary_till_previous_sem.columns]
                    summary_till_previous_sem = summary_till_previous_sem.reset_index()

                    final = pd.merge(pivot, summary_till_previous_sem, on='ukid', how='left')
                    final = pd.merge(final, summary_till_current_sem, on='ukid', how='left')
                else:
                    final = pd.merge(pivot, summary_till_current_sem, on='ukid', how='left')

                no_of_cols_pivot = len(final.columns)

                # Define Excel Writer
                fileName = _sanitize_filename(row['programme_name']) + '-' + str(row['year_of_joining'])
                term_name_safe = _sanitize_filename(row["term_name_regular"])  # Replace illegal chars
                # Save under the same base path the folders were created in (line ~478),
                # and make sure the term folder exists before writing.
                out_dir = os.path.join(downloads_path, output_folder_name, term_name_safe)
                os.makedirs(out_dir, exist_ok=True)
                writer = pd.ExcelWriter(os.path.join(out_dir, f'{fileName}.xlsx'))

                # Main Table to Excel
                final.index = final.index + 1
                final.to_excel(writer, sheet_name='Sheet1', index=True, startrow=7)

                # Dynamic adjust Column Width of pivot
                try:
                    for column in final:
                        column_width = max(final[column].astype(str).map(len).max(), len(column))
                        col_idx = final.columns.get_loc(column)
                        writer.sheets['Sheet1'].set_column(col_idx, col_idx, column_width)
                except ValueError:
                    pass

                # Define sheet headers
                workbook = writer.book
                worksheet = writer.sheets['Sheet1']

                header_alignment_col_idx = int(pivot.shape[1] / 2) if setting['header'][
                                                                          'report_header_alignment'] == 'center' else 0
                headerSize = setting['header']['report_header_font_size']

                # write header details
                worksheet.merge_range('A1:' + number_to_alphabet(pivot.shape[1] + 1).upper() + '1', instance_name,
                                      workbook.add_format(
                                          {'align': 'center', 'bold': True, 'color': '#000234', 'size': headerSize}))
                worksheet.merge_range('A2:' + number_to_alphabet(pivot.shape[1] + 1).upper() + '2',
                                      'Programme - ' + row['programme_name'],
                                      workbook.add_format(
                                          {'align': 'center', 'bold': True, 'color': '#000234', 'size': headerSize}))
                worksheet.merge_range('A3:' + number_to_alphabet(pivot.shape[1] + 1).upper() + '3',
                                      'Batch Year - ' + str(row['year_of_joining']),
                                      workbook.add_format(
                                          {'align': 'center', 'bold': True, 'color': '#000234', 'size': headerSize}))
                worksheet.merge_range('A4:' + number_to_alphabet(pivot.shape[1] + 1).upper() + '4',
                                      'Term - ' + row['term_name_regular'],
                                      workbook.add_format(
                                          {'align': 'center', 'bold': True, 'color': '#000234', 'size': headerSize}))
                worksheet.merge_range('A5:' + number_to_alphabet(pivot.shape[1] + 1).upper() + '5', 'Session - ',
                                      workbook.add_format(
                                          {'align': 'center', 'bold': True, 'color': '#000234', 'size': headerSize}))

                # define sheet footers
                footer_left_idx = 0
                footer_mid_idx = int(pivot.shape[1] / 2)
                footer_right_idx = pivot.shape[1] + 1

                footer_start_row = 7 + pivot.shape[0] + 8  # 7rows left before pivot table and 8rows after pivot

                # write footer details
                # row1
                if setting['footer']['row1'][0] != '-':
                    worksheet.write(footer_start_row, footer_left_idx, setting['footer']['row1'][0],
                                    workbook.add_format({'bold': True, 'color': '#000234',
                                                         'size': setting['footer']['report_header_font_size']}))

                if setting['footer']['row1'][1] != '-':
                    worksheet.write(footer_start_row, footer_mid_idx, setting['footer']['row1'][1],
                                    workbook.add_format({'bold': True, 'color': '#000234',
                                                         'size': setting['footer']['report_header_font_size']}))

                if setting['footer']['row1'][2] != '-':
                    worksheet.write(footer_start_row, footer_right_idx, setting['footer']['row1'][2],
                                    workbook.add_format({'bold': True, 'color': '#000234',
                                                         'size': setting['footer']['report_header_font_size']}))

                # row2
                if setting['footer']['row2'][0] != '-':
                    worksheet.write(footer_start_row + 5, footer_left_idx, setting['footer']['row2'][0],
                                    workbook.add_format({'bold': True, 'color': '#000234',
                                                         'size': setting['footer']['report_header_font_size']}))

                if setting['footer']['row2'][1] != '-':
                    worksheet.write(footer_start_row + 5, footer_mid_idx, setting['footer']['row2'][1],
                                    workbook.add_format({'bold': True, 'color': '#000234',
                                                         'size': setting['footer']['report_header_font_size']}))

                if setting['footer']['row2'][2] != '-':
                    worksheet.write(footer_start_row + 5, footer_right_idx, setting['footer']['row2'][2],
                                    workbook.add_format({'bold': True, 'color': '#000234',
                                                         'size': setting['footer']['report_header_font_size']}))

                # Apply borders
                border_fmt = workbook.add_format({'bottom': 4, 'top': 4, 'left': 4, 'right': 4})
                worksheet.conditional_format(xlsxwriter.utility.xl_range(8, 0, len(final) + 9, len(final.columns) + 1),
                                             {'type': 'no_errors', 'format': border_fmt})

                try:
                    for i, width in enumerate(get_col_widths(final)):
                        worksheet.set_column(i, i, width)
                except ValueError:
                    pass

                writer.close()
                print('\tReport Generated')
            except OSError as e:
                print(f'\tFailed to save file: {e}')
            except Exception as e:
                print(f'\tSome Error Occured: {e}')
