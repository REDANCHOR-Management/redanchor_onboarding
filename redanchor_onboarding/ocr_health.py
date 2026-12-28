"""Document-free health check for the bundled English OCR engine."""

import frappe


@frappe.whitelist(methods=["GET"])
def check_english():
    if "System Manager" not in frappe.get_roles():
        frappe.throw("System Manager access is required.", frappe.PermissionError)

    try:
        from tesserocr import PSM, PyTessBaseAPI

        from .enrollment_ocr import language_data_directory

        with PyTessBaseAPI(path=language_data_directory(frappe.conf.get("redanchor_enrollment_tessdata")),
                            lang="eng", psm=PSM.AUTO) as engine:
            status = "PASS" if engine.GetInitLanguagesAsString() == "eng" else "ERROR"
    except Exception:
        # The probe reports only health, even if a library error contains a server path.
        status = "ERROR"

    return {"status": status}


@frappe.whitelist(methods=["GET"])
def status():
    """Report only release gates, without exposing any configuration values."""
    if "System Manager" not in frappe.get_roles():
        frappe.throw("System Manager access is required.", frappe.PermissionError)

    from .enrollment_access import LOCAL, SETTINGS, enabled, pcr_available
    from .enrollment_review import enabled as external_enabled

    return {
        "site_override": LOCAL in frappe.conf,
        "local_for_hr": enabled(),
        "one_draft": LOCAL not in frappe.conf and frappe.db.get_single_value(SETTINGS, "mode") == "One draft",
        "hr_role": "HR Manager" in frappe.get_roles(),
        "approval": bool(frappe.conf.get("redanchor_intake_approval_enabled")),
        "external": external_enabled(),
        "pcr": pcr_available(),
    }
