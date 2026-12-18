"""
Expand the report activation summary into one row per (report, tenant),
enriched with tenant details from the tenants export.

Output columns:
    report_name, module_name, activated_tenant_count, tenant_id, tenant_name, status, domain

Reports with no activated tenants ("(none)") are kept as a single row with
blank tenant columns. Tenant IDs not found in the tenants file are kept with
blank name/status/domain.

module_name comes from the fixed REPORTS_BY_MODULE mapping below (classified
once from the report names). The script stops if a report is not mapped, so
new reports must be added to the mapping by hand.
"""

import html
import sys

import pandas as pd

# ---- Report -> module mapping (modules are restricted to these keys) ----
REPORTS_BY_MODULE = {
    "Admissions": [
        "admission_applicants_report", "admission_form_mapping_report", "admission_tracker_report",
        "admisssion_tracker_report", "offer_letter_status_report", "seat_allocation_report",
        "programme_intake_report", "programme_batch_quota_report", "term_programme_batch_intake_report",
    ],
    "Academics": [
        "active_and_inactive_term_details_report", "chc_request_report", "class_group_summary_report",
        "class_swap_report", "class-student_report", "course_catalogue_report", "course_list",
        "course_planner_report", "course_registration_cohort_report",
        "course_wise_student_registration_summary_report", "curriculum_component_report",
        "curriculum_course_mapping_detail_report", "curriculum_set-up_report", "deleted_slots_report",
        "department_list", "draft_206_1790670675678", "faculty_resource_mapping_report",
        "faculty_resource_report", "parent_details_report", "programme_batch_level_registration_report",
        "programme_batch_session_wise_student_registration_report", "programme_details",
        "programme_language_test", "programme_multi", "programme_section_report",
        "programme_specialisation_report", "session_action_summary_report", "slot_management_report",
        "student_basic_details_report", "student_course_removed_report", "student_fixed_field_report",
        "student_level_eligibility_report", "student_parent_mapping_report", "student_raw_data_report",
        "student_registration_report", "student_status_report", "student_summary_report",
        "student_wise_course_registration_count", "student_wise_registration_summary_report",
        "term-wise_programme_curriculum_status_report", "time_table_report",
    ],
    "Attendance": [
        "attendance_course_level_pivoted", "attendance_exception_lesson_level_report",
        "attendance_exception_report", "class_wise_attendance_report",
        "course_/_department_/_term_wise_attendance_report", "department_wise_attendance_report",
        "programme_wise_attendance_report", "student_class_attendance_report",
        "student_course_attendance_report", "student_datewise_attendance", "student_lesson_attendance",
        "student_overall_attendance_report", "student_slot_attendance_report",
    ],
    "Examinations": [
        "active_backlog_report", "answer_sheet_evaluation_report", "course_level_tabulation_report",
        "course-assessment_level_tabulation_report", "course-component_level_tabulation_report",
        "course-component-assessment_level_tabulation_report", "division-wise_performance_report",
        "exam_enrollment_report", "exam_schedule_course-wise_student_report",
        "exam_schedule_overall_date_sheet_report", "examination_schema_mapping_report",
        "faculty_wise_gradebook_report", "grade_pivot_chart", "moderation_entry_report",
        "moderation_student_level_summary", "performance_report", "programme-wise_performance_report",
        "progression_policy_report", "question_bank_report", "question_paper_config_status_report",
        "questionwise_marks_report", "student_course_assessment_marks_report",
        "student_exam_result_analysis", "student_gradebook_report", "student_progression_report",
        "student_transcript_report", "term_consolidated_report",
    ],
    "OBE": [
        "co-po_matrix", "course_attainment_report", "lms_co_mapping_report", "obe_syllabus_report",
        "po_/_pso_attainment_report", "programme_attainment_report", "topic_level_outcome_report",
    ],
    "Feedback & Survey": [
        "faculty_course_feedback_low_score_report", "faculty_feedback_low_score_report",
        "faculty_teaching_performance_by_course_report", "faculty_template_report",
        "feedback_class_student_status_report", "feedback_consolidated_report",
        "feedback_course_details_report", "feedback_faculty_course_details_report",
        "feedback_question_analysis_report", "feedback_question_template_report",
        "feedback_session_programme_batch_report", "survey_audience_report", "survey_event_report_report",
        "survey_question_analysis_report", "survey_question_response_report",
        "survey_question_response_with_anonymous_report", "survey_section_anonymous_student_report",
        "survey_section_non-anonymous_student_report", "survey_student_section_question_answer_report",
        "user_event_wise_report(anonymous)", "user_event_wise_report(non_anonymous)",
    ],
    "Fee & Finance": [
        "asset_excess_report", "bits_fee_collection_template", "collection_report", "consolidated_fee_dues",
        "consolidated_fee_dues_report", "consolidated_fee_register_report", "day_wise_ledger_summary",
        "defaulter_report", "department_fee_head_level_summary", "department_quota_level_summary",
        "dues_head_and_programme_wise_pivoted_report", "excess_report", "fee_head-wise_settlement_report",
        "fee_head-wise_settlement_report.", "fee_payment_log_report", "fee_plan_master_report",
        "fee_plan_programme_and_batch_mapping_status_report", "fee_plan_report", "fee_status_report",
        "headwise_report", "installment_report", "invoice_report", "overall_transaction_report",
        "projection_report", "scholarship_report", "single_view_consolidated_fee_report",
        "single_view_headwise_report", "student_fee_report", "student_ledger_report",
        "test_day_wise_ledger_summary", "test_single_view_consolidated_fee_report",
        "transaction_fee_head_detail_report", "user_wise_fee_policy_option_report", "waiver_report",
    ],
    "Accounts": [
        "chart_of_account_creation", "chart_of_account_group_creation", "chart_of_accounts",
        "credit_note_report", "payment_approval_status_report",
    ],
    "Hostel & Mess": [
        "datewise_student_hostel_attendance", "hostel_allotment_blocked_student_report",
        "hostel_allotment_notification_settings_report", "hostel_allotment_report",
        "mess_datewise_user_report",
    ],
    "Transport": [
        "transport_management_report", "transport_route_and_pickup_point_report",
    ],
    "Access Management": [
        "access_hostel_timings_report", "access_management_movement_report",
        "access_management_movement_summary_report", "access_management_student_level_report",
        "access_member_eligibility_report", "access_member_restricted_report", "access_request_report",
        "access_user_disciplinary_report", "gate_pass_disciplinary_action_report",
        "gate_pass_movement_report", "student_level_access_report",
    ],
    "Infrastructure & Assets": [
        "academic_booking_report", "fixed_asset_allotment", "fixed_asset_report",
        "infrastructure_booking_report", "infrastructure_report",
    ],
    "Placement": [
        "organisation_level_placement_report", "placement_organization_contact_details",
        "placement_organizations_contact_details", "student_level_placement_report",
    ],
    "Mentoring": [
        "mentee_without_mentor_report", "mentor_mentee_report", "mentor_without_mentee_report",
        "student_wellness_monitoring_report",
    ],
    "HR & Staff": [
        "payroll_paysheet_report", "reportee_reports_to_reporter", "sa_daywise_report", "sa_daywise_reportt",
        "sal_pivot_report", "selfie_based_staff_attendance_day_wise_report",
        "staff_attendance_day_wise_report", "staff_attendance_leave_summary_report",
        "staff_attendance_status_report", "staff_basic_details_report",
        "staff_e-portfolio_cluster_section_report", "staff_e-portfolio_report", "staff_fixed_fields_report",
        "staff_leave_request_report", "staff_leave_summary_report",
    ],
    "Alumni": [
        "alumni_basic_details_report", "alumni_fixed_fields_report",
    ],
    "User & License Management": [
        "admin_privilege_report", "alumni_license_report", "alumni_login_report",
        "alumni_not_logged_in_report", "faculty_&_administrator_license_report",
        "faculty_&_administrator_login_report", "faculty_&_administrator_not_logged_in_report",
        "login_report", "parent_license_report", "parent_login_report", "parent_not_logged_in_report",
        "prospective_student_license_report", "prospective_student_login_report",
        "prospective_student_not_logged_in_report", "roles_and_privileges_audit_logs_report",
        "student_license_report", "student_login_report", "student_not_logged_in_report",
        "user_details_1_test",
    ],
    "Forms": [
        "legacy_form_field_report", "legacy_form_list_report", "legacy_report", "smart_form_field_report",
        "smart_form_list_report", "smart_form_report",
    ],
    "LMS": [
        "class_faculty_engagement_report", "class_level_engagement_report", "content_management_report",
        "course_level_engagement_report", "course_level_engagement_student_report",
        "department_level_engagement_report", "learning_pathway_report", "student_engagement_report",
        "student_quiz_summary_report",
    ],
    "Integrations": [
        "accounting_integration_sync_report", "student_integration_report", "tally_demand_report",
        "tally_payment_report",
    ],
}

MODULE_BY_REPORT = {}
for _module, _reports in REPORTS_BY_MODULE.items():
    for _report in _reports:
        if _report in MODULE_BY_REPORT:
            raise ValueError(f"{_report} is mapped to both {MODULE_BY_REPORT[_report]} and {_module}")
        MODULE_BY_REPORT[_report] = _module
# -------------------------------------------------------------------------

# ---- Set your file paths here ----
REPORTS_CSV = r"C:\Users\suraj\Downloads\_SELECT_r_name_AS_report_name_r_state_AS_report_state_COUNT_a_te_202612171600.csv"
TENANTS_CSV = r"C:\Users\suraj\Downloads\tenants-1797590484618.csv"
OUTPUT_CSV = r"C:\Users\suraj\Downloads\report_tenants_expanded.csv"
# ----------------------------------


def main():
    reports = pd.read_csv(REPORTS_CSV, dtype=str, keep_default_na=False)
    tenants = pd.read_csv(TENANTS_CSV, dtype=str, keep_default_na=False)

    reports["report_name"] = reports["report_name"].str.strip()
    unmapped = sorted(set(reports["report_name"]) - MODULE_BY_REPORT.keys())
    if unmapped:
        sys.exit(
            "These reports have no module in REPORTS_BY_MODULE; add them and re-run:\n  "
            + "\n  ".join(unmapped)
        )
    reports["module_name"] = reports["report_name"].map(MODULE_BY_REPORT)

    tenants = tenants.rename(columns={"id": "tenant_id", "name": "tenant_name"})
    tenants["tenant_id"] = tenants["tenant_id"].str.strip()
    tenants["tenant_name"] = tenants["tenant_name"].map(lambda s: html.unescape(s).strip())
    tenants = tenants[["tenant_id", "tenant_name", "status", "domain"]].drop_duplicates("tenant_id")

    # "58, 59, 74" -> ["58", "59", "74"]; "(none)" -> [""]
    def split_ids(value):
        value = value.strip()
        if not value or value == "(none)":
            return [""]
        return [v.strip() for v in value.split(",") if v.strip()]

    reports["tenant_id"] = reports["activated_tenant_list"].map(split_ids)
    expanded = reports.explode("tenant_id")[["report_name", "module_name", "activated_tenant_count", "tenant_id"]]

    result = expanded.merge(tenants, on="tenant_id", how="left").fillna("")
    result["activated_tenant_count"] = result["activated_tenant_count"].astype(int)
    result = result[
        ["report_name", "module_name", "activated_tenant_count", "tenant_id", "tenant_name", "status", "domain"]
    ]

    result.to_csv(OUTPUT_CSV, index=False, encoding="utf-8-sig")

    unmatched = sorted(
        {t for t in result.loc[(result["tenant_id"] != "") & (result["tenant_name"] == ""), "tenant_id"]},
        key=int,
    )
    print(f"Wrote {len(result)} rows for {reports['report_name'].nunique()} reports -> {OUTPUT_CSV}")
    if unmatched:
        print(f"Tenant IDs not found in tenants file: {', '.join(unmatched)}")


if __name__ == "__main__":
    main()
