"""Prepare the reviewed snapshot for the existing PCR Enrollment adapter."""
from uuid import uuid4

import frappe

from .enrollment_documents import ensure_aadhaar_copy
from .enrollment_ocr import normalize_field

HOLDER = "custom_enrollment_bank_holder"
REVISION = "custom_enrollment_bank_revision"
BANK_FIELDS = {"bank_ac_no": "bank_account_number", "ifsc_code": "ifsc_code"}


def set_reviewed_bank_details(intake, employee, mode):
    if mode not in {"now", "later"}:
        frappe.throw("Choose when to verify the bank details.")
    ensure_aadhaar_copy(intake)
    holder = normalize_field("account_holder", intake.get(HOLDER))
    account = normalize_field("account_number", intake.get(BANK_FIELDS["bank_ac_no"]))
    ifsc = normalize_field("ifsc", intake.get(BANK_FIELDS["ifsc_code"]))
    if not (holder and account and ifsc):
        frappe.throw("Enter the account-holder name, account number and IFSC.")
    pan = intake.get("pan_number")
    if pan and not normalize_field("pan", pan):
        frappe.throw("Check the PAN number or leave it blank.")
    employee.update({
        HOLDER: holder, REVISION: uuid4().hex,
        "bank_ac_no": account, "ifsc_code": ifsc,
        "bank_name": intake.get("bank_name"), "pan_number": normalize_field("pan", pan),
    })
    employee.flags.redanchor_enrollment_bank_review = True
    # Account data is reviewed. A PCR response is required before marking it verified.


def bank_receipt(employee):
    return {
        "bank_revision": employee.get(REVISION),
        "bank_status": "Pending",
        "pcr_available": frappe.conf.get("redanchor_enrollment_pcr_route_verified") is True,
    }


def invalidate_edited_bank_details(employee, method=None):
    previous = employee.get_doc_before_save()
    old = previous.get(REVISION) if previous else None
    if not old:
        if employee.get(REVISION) and not employee.flags.redanchor_enrollment_bank_review:
            frappe.throw("Use the Enrollment review to set the bank revision.", frappe.PermissionError)
        return
    if employee.get(REVISION) != old:
        frappe.throw("The bank review revision is maintained by Enrollment.", frappe.PermissionError)
    changed = any(employee.get(field) != previous.get(field) for field in BANK_FIELDS)
    holder_changed = employee.get(HOLDER) not in (None, "", previous.get(HOLDER))
    if changed or holder_changed:
        employee.set(REVISION, uuid4().hex)
        employee.set("custom_bank_verified", 0)
