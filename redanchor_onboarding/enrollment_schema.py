"""Install only the form fields and scoped Client Script used by unified Enrollment."""
from hashlib import sha256
from pathlib import Path

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from .enrollment_documents import INTAKE, UPLOAD_AREA, AADHAAR_FILE, AADHAAR_DIGEST
from .enrollment_bank import HOLDER, REVISION
from .enrollment_access import install_local_switch
from .enrollment_review import TICKET

SCRIPT_NAME = "REDANCHOR Onboarding - Review Scan Preview"
PREVIOUS_SOURCE = "a6ded251abc92e961bfa8d9747da21f88df4c19344ca2dbbf8ed2c429e199913"


def install_unified_enrollment():
    if not frappe.db.exists("DocType", INTAKE):
        return
    install_local_switch()
    create_custom_fields({
        INTAKE: [
            {"fieldname": UPLOAD_AREA, "label": "Documents", "fieldtype": "HTML",
             "insert_after": "mobile_number", "hidden": 1, "no_copy": 1},
            {"fieldname": HOLDER, "label": "Account-holder name", "fieldtype": "Data",
             "insert_after": "bank_account_number", "hidden": 1, "no_copy": 1},
            {"fieldname": "custom_enrollment_pin_code", "label": "PIN code", "fieldtype": "Data",
             "insert_after": "aadhaar_address", "hidden": 1, "no_copy": 1},
            {"fieldname": AADHAAR_FILE, "label": "Selected Aadhaar photo", "fieldtype": "Data",
             "insert_after": UPLOAD_AREA, "hidden": 1, "no_copy": 1, "read_only": 1},
            {"fieldname": AADHAAR_DIGEST, "label": "Selected photo checksum", "fieldtype": "Data",
             "insert_after": AADHAAR_FILE, "hidden": 1, "no_copy": 1, "read_only": 1},
            {"fieldname": TICKET, "label": "Document field review", "fieldtype": "Data",
             "insert_after": AADHAAR_DIGEST, "hidden": 1, "no_copy": 1, "read_only": 1},
            {"fieldname": "custom_enrollment_bank_approved", "label": "Bank details reviewed",
             "fieldtype": "Check", "insert_after": HOLDER, "hidden": 1, "no_copy": 1, "read_only": 1},
        ],
        "Employee": [
            {"fieldname": HOLDER, "label": "Reviewed account-holder name", "fieldtype": "Password",
             "insert_after": "bank_ac_no", "hidden": 1, "no_copy": 1, "read_only": 1},
            {"fieldname": REVISION, "label": "Enrollment bank revision", "fieldtype": "Data",
             "insert_after": HOLDER, "hidden": 1, "no_copy": 1, "read_only": 1},
        ],
    }, update=False)
    source = (Path(__file__).parent / "public" / "js" / "enrollment_intake.js").read_text(encoding="utf-8")
    if not frappe.db.exists("Client Script", SCRIPT_NAME):
        frappe.get_doc({"doctype": "Client Script", "name": SCRIPT_NAME, "__newname": SCRIPT_NAME,
                        "dt": INTAKE, "view": "Form", "enabled": 1, "script": source}).insert()
        return
    script = frappe.get_doc("Client Script", SCRIPT_NAME)
    if script.dt != INTAKE or script.view != "Form" or not script.enabled:
        frappe.throw("The Enrollment Client Script has a different scope.")
    if script.script == source:
        return
    if sha256(script.script.encode("utf-8")).hexdigest() != PREVIOUS_SOURCE:
        frappe.throw("The existing Enrollment Client Script changed. Review it before migration.")
    script.script = source
    script.save()
