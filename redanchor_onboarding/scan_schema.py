"""Install the scan-copy controls on the existing intake form."""
import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

INTAKE = "Employee Intake Form"
SCAN_FIELD = "custom_scan_copy"
PREVIOUS_ANCHOR = "hr_remarks"
HR_ANCHOR = "custom_hr_full_dob"


def install_scan_fields():
    if not frappe.db.exists("DocType", INTAKE):
        return
    hr_anchor_available = frappe.get_meta(INTAKE).has_field(HR_ANCHOR)
    anchor = HR_ANCHOR if hr_anchor_available else PREVIOUS_ANCHOR
    create_custom_fields({
        INTAKE: [
            {"fieldname": SCAN_FIELD, "label": "Approved scan copy", "fieldtype": "Attach",
             "insert_after": anchor, "no_copy": 1,
             "depends_on": "eval:doc.docstatus === 0 && !doc.created_employee"},
            {"fieldname": "custom_scan_status", "label": "Scan status", "fieldtype": "Data",
             "read_only": 1, "no_copy": 1, "insert_after": "custom_scan_copy"},
            {"fieldname": "custom_scan_suggestions", "label": "Scan suggestions for HR", "fieldtype": "Small Text",
             "read_only": 1, "no_copy": 1, "insert_after": "custom_scan_status"},
            {"fieldname": "custom_scan_file", "label": "Scan file reference", "fieldtype": "Data",
             "read_only": 1, "hidden": 1, "no_copy": 1, "insert_after": "custom_scan_suggestions"},
            {"fieldname": "custom_scan_preview", "label": "Scan preview review record", "fieldtype": "Small Text",
             "read_only": 1, "hidden": 1, "no_copy": 1, "insert_after": "custom_scan_digest"},
            {"fieldname": "custom_scan_digest", "label": "Scan copy digest", "fieldtype": "Data",
             "read_only": 1, "hidden": 1, "no_copy": 1, "insert_after": "custom_scan_file"},
        ]
    }, update=False)

    # Move only the original rollout layout. Preserve any later site customization.
    scan_field = {"dt": INTAKE, "fieldname": SCAN_FIELD}
    if hr_anchor_available and frappe.db.get_value("Custom Field", scan_field, "insert_after") == PREVIOUS_ANCHOR:
        frappe.db.set_value("Custom Field", scan_field, "insert_after", HR_ANCHOR)
        frappe.clear_cache(doctype=INTAKE)
