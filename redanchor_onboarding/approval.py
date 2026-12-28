"""Frappe server action for the existing Employee Intake Form."""
from datetime import date

import frappe
from frappe.utils import get_datetime

INTAKE = "Employee Intake Form"
FIELD_MAP = {
    "custom_hr_first_name": "first_name",
    "custom_hr_middle_name": "middle_name",
    "custom_hr_last_name": "last_name",
    "custom_hr_full_dob": "date_of_birth",
    "custom_hr_gender": "gender",
    "custom_intake_company": "company",
    "custom_intake_joining_date": "date_of_joining",
    "custom_intake_department": "department",
    "custom_intake_designation": "designation",
    "mobile_number": "cell_number",
    "custom_intake_client": "custom_client_name",
    "custom_intake_notice_days": "notice_number_of_days",
    "custom_intake_probation_days": "custom_probation_days",
    "custom_intake_permanent_address": "permanent_address",
    "custom_intake_ctc": "ctc",
    "custom_intake_hours_per_shift": "custom_working_hours_per_shift",
    "aadhaar_number": "custom_aadhar_number",
}
_APPROVAL_FLAG = "redanchor_intake_approval_link"

REQUIRED = (
    "first_name", "date_of_birth", "gender", "company",
    "date_of_joining", "cell_number",
    "custom_client_name", "notice_number_of_days", "custom_probation_days",
    "permanent_address", "ctc", "custom_working_hours_per_shift", "custom_aadhar_number",
)

@frappe.whitelist(methods=["POST"])
def approve_and_create_employee(docname, reviewed_modified):
    from .enrollment_access import enabled
    if enabled(docname):
        frappe.throw("Use the creation action on the reviewed document intake.")
    return _approve_employee(docname, reviewed_modified)


def _approve_employee(docname, reviewed_modified, *, bank_mode=None):
    frappe.only_for("HR Manager")
    if not frappe.conf.get("redanchor_intake_approval_enabled"):
        frappe.throw("Employee creation from intake is disabled.")

    intake = frappe.get_doc(INTAKE, docname, for_update=True)
    intake.check_permission("write")
    if intake.created_employee:
        linked = frappe.get_doc("Employee", intake.created_employee)
        linked.check_permission("read")
        result = {"employee": linked.name, "created": False}
        if bank_mode is not None:
            from .enrollment_bank import bank_receipt
            result.update(bank_receipt(linked))
        return result
    if not reviewed_modified or intake.modified != get_datetime(reviewed_modified):
        frappe.throw("This intake changed. Reload and review the saved form.")
    if intake.docstatus != 0:
        frappe.throw("Open an editable intake draft to create the Employee.")
    if not intake.get("custom_offline_aadhaar_verified"):
        frappe.throw("Confirm offline Aadhaar verification before approving.")

    def present(value):
        return value is not None and (not isinstance(value, str) or bool(value.strip()))

    fields = {dst: intake.get(src) for src, dst in FIELD_MAP.items() if present(intake.get(src))}
    missing = [key for key in REQUIRED if not present(fields.get(key))]
    if missing:
        meta = frappe.get_meta(INTAKE)
        labels = [meta.get_label(src) or src for src, dst in FIELD_MAP.items() if dst in missing]
        frappe.throw("Complete these fields first: " + ", ".join(labels))
    try:
        dob = date.fromisoformat(str(fields["date_of_birth"]))
        joining = date.fromisoformat(str(fields["date_of_joining"]))
    except ValueError:
        frappe.throw("Enter a full verified date of birth and joining date.")
    if dob >= joining or dob > date.today():
        frappe.throw("Check the verified date of birth and joining date.")

    employee = frappe.new_doc("Employee")
    employee.update({"status": "Inactive", "create_user_automatically": 0, **fields})
    if bank_mode is not None:
        from .enrollment_bank import set_reviewed_bank_details
        set_reviewed_bank_details(intake, employee, bank_mode)
    missing_native = employee._get_missing_mandatory_fields()
    if missing_native:
        frappe.throw("Complete the required Employee fields: " + ", ".join(field for field, _ in missing_native))
    employee.insert()
    if bank_mode is not None:
        saved = frappe.db.get_value("Employee", employee.name, [
            "status", "user_id", "custom_bank_verified", "custom_bank_lock", "custom_payment_clearance",
        ], as_dict=True)
        if (not saved or saved.status != "Inactive" or saved.user_id or saved.custom_bank_verified
                or saved.custom_bank_lock or saved.custom_payment_clearance):
            frappe.throw("Employee creation stopped. Check the Inactive status and bank controls.")
    frappe.flags[_APPROVAL_FLAG] = (intake.name, employee.name)
    try:
        intake.created_employee = employee.name
        intake.verification_status = "Verified"
        if bank_mode is not None:
            intake.custom_enrollment_bank_approved = 1
        intake.save()
    finally:
        frappe.flags.pop(_APPROVAL_FLAG, None)
    result = {"employee": employee.name, "created": True}
    if bank_mode is not None:
        from .enrollment_bank import bank_receipt
        result.update(bank_receipt(employee))
    return result


def protect_employee_link(doc, method=None):
    """Keep standard Desk/API edits from setting or clearing the approval link."""
    previous = doc.get_doc_before_save()
    old = previous.get("created_employee") if previous else None
    new = doc.get("created_employee") or None
    old_status = previous.get("verification_status") if previous else None
    new_status = doc.get("verification_status")
    old_bank_approved = previous.get("custom_enrollment_bank_approved") if previous else 0
    new_bank_approved = doc.get("custom_enrollment_bank_approved") or 0
    if bool(old_bank_approved) != bool(new_bank_approved) and not (
        not old_bank_approved and not old and new and
        frappe.flags.get(_APPROVAL_FLAG) == (doc.name, new)
    ):
        frappe.throw("Use the approval action to lock the reviewed bank details.", frappe.PermissionError)
    changed_verification = old_status != new_status and "Verified" in (old_status, new_status)
    if old and any(doc.get(field) != previous.get(field) for field in (
        *FIELD_MAP, "custom_offline_aadhaar_verified", *(
            ("custom_enrollment_bank_holder", "bank_account_number", "ifsc_code", "pan_number",
             "bank_name", "aadhaar_address", "custom_enrollment_pin_code")
            if previous.get("custom_enrollment_bank_approved") else ()
        ),
    )):
        frappe.throw("The approved intake is locked.", frappe.PermissionError)
    if (old or None) == new and not changed_verification:
        return
    if (old or not new or new_status != "Verified"
        or frappe.flags.get(_APPROVAL_FLAG) != (doc.name, new)):
        frappe.throw("Use the approval action to verify and link an Employee.", frappe.PermissionError)
