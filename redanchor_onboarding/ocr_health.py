"""Document-free health check for the bundled English OCR engine."""

import frappe


@frappe.whitelist(methods=["GET"])
def check_english():
    if "System Manager" not in frappe.get_roles():
        frappe.throw("System Manager access is required.", frappe.PermissionError)

    try:
        from tesserocr import PSM, PyTessBaseAPI

        from .enrollment_ocr import language_data_directory

        with PyTessBaseAPI(path=language_data_directory(), lang="eng", psm=PSM.AUTO) as engine:
            status = "PASS" if engine.GetInitLanguagesAsString() == "eng" else "ERROR"
    except Exception:
        # The probe reports only health, even if a library error contains a server path.
        status = "ERROR"

    return {"status": status}
