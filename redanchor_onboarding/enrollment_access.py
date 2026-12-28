"""Local scanner access on this site. Provider and PCR gates remain independent."""

import frappe

SETTINGS = "Onboarding Scan Settings"
LOCAL = "redanchor_unified_intake_enabled"


def enabled(docname=None):
    # An explicit site configuration always wins, including a hard stop.
    if LOCAL in frappe.conf:
        return frappe.conf.get(LOCAL) is True
    mode = frappe.db.get_single_value(SETTINGS, "mode")
    if mode == "HR Managers":
        return True
    if mode != "One draft" or not docname or "System Manager" not in frappe.get_roles():
        return False
    return (docname == frappe.db.get_single_value(SETTINGS, "pilot_intake") and
            frappe.db.get_value("Employee Intake Form", docname, "owner") == frappe.session.user)


def pcr_available():
    if frappe.conf.get("redanchor_enrollment_pcr_route_verified") is not True:
        return False
    for method in ("pcr_request_enrollment_bank_check", "pcr_apply_enrollment_bank_result"):
        if not frappe.db.exists("Server Script", {
            "script_type": "API", "api_method": method, "allow_guest": 0, "disabled": 0,
        }):
            return False
    return True


def install_local_switch():
    """One native, admin-only setting. A new installation never enables scanning."""
    if frappe.db.exists("DocType", SETTINGS):
        meta = frappe.get_meta(SETTINGS)
        if (not meta.issingle or not meta.has_field("mode") or not meta.has_field("pilot_intake")
                or not meta.permissions or any(p.role != "System Manager" for p in meta.permissions)):
            frappe.throw("Existing Onboarding Scan Settings do not match the restricted scanner control.")
        return
    frappe.get_doc({
        "doctype": "DocType", "name": SETTINGS, "module": "REDANCHOR Onboarding",
        "custom": 1, "issingle": 1, "track_changes": 1,
        "permissions": [{"role": "System Manager", "read": 1, "write": 1, "create": 1}],
        "fields": [
            {"fieldtype": "Select", "fieldname": "mode", "label": "Local document scanning",
             "options": "Off\nOne draft\nHR Managers", "default": "Off", "reqd": 1,
             "description": "One draft is limited to the owner of that draft with both HR Manager and System Manager roles. Site configuration takes priority."},
            {"fieldtype": "Data", "fieldname": "pilot_intake", "label": "Intake draft ID",
             "depends_on": "eval:doc.mode == 'One draft'",
             "mandatory_depends_on": "eval:doc.mode == 'One draft'"},
        ],
    }).insert()
