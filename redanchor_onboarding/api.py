import frappe


@frappe.whitelist()
def process_employee_intake(docname):
    """
    Test function to verify custom app integration.
    """
    doc = frappe.get_doc("Employee Intake Form", docname)

    # Update test fields
    doc.db_set("ocr_process_status", "Completed")
    doc.db_set(
        "ocr_process_log",
        "Custom app API executed successfully."
    )
    doc.db_set(
        "ocr_raw_text",
        "redanchor_onboarding.process_employee_intake() ran successfully."
    )

    return {
        "status": "success",
        "docname": docname
    }
