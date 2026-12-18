"""Install the scan-copy controls on the existing intake form."""
import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

INTAKE = "Employee Intake Form"


def install_scan_fields():
    if not frappe.db.exists("DocType", INTAKE):
        return
    create_custom_fields({
        INTAKE: [
            {"fieldname": "custom_scan_copy", "label": "Approved scan copy", "fieldtype": "Attach",
             "insert_after": "hr_remarks", "no_copy": 1,
             "depends_on": "eval:doc.docstatus === 0 && !doc.created_employee"},
            {"fieldname": "custom_scan_status", "label": "Scan status", "fieldtype": "Data",
             "read_only": 1, "no_copy": 1, "insert_after": "custom_scan_copy"},
            {"fieldname": "custom_scan_suggestions", "label": "Scan suggestions for HR", "fieldtype": "Small Text",
             "read_only": 1, "no_copy": 1, "insert_after": "custom_scan_status"},
            {"fieldname": "custom_scan_file", "label": "Scan file reference", "fieldtype": "Data",
             "read_only": 1, "hidden": 1, "no_copy": 1, "insert_after": "custom_scan_suggestions"},
            {"fieldname": "custom_scan_digest", "label": "Scan copy digest", "fieldtype": "Data",
             "read_only": 1, "hidden": 1, "no_copy": 1, "insert_after": "custom_scan_file"},
        ]
    }, update=False)
