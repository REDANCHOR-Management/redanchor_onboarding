import base64
import frappe
import requests


@frappe.whitelist()
def process_employee_intake(docname):
    """
    Read Aadhaar Card FRONT from Employee Intake Form,
    send it to Google Vision API,
    and store the full OCR text in OCR Raw Text.
    """

    doc = frappe.get_doc("Employee Intake Form", docname)

    try:
        # Mark processing started
        doc.db_set("ocr_process_status", "Processing")
        doc.db_set("ocr_process_log", "Starting Google Vision OCR...")

        # Check attachment
        if not doc.aadhaar_card:
            doc.db_set("ocr_process_status", "Failed")
            doc.db_set("ocr_process_log", "Aadhaar Card FRONT not attached.")
            return

        # Read API key from OCR Settings
        settings = frappe.get_doc("OCR Settings")
        api_key = settings.get_password("google_vision_api_key")

        if not api_key:
            doc.db_set("ocr_process_status", "Failed")
            doc.db_set("ocr_process_log", "Google Vision API key not found.")
            return

        # Get the attached file
        file_doc = frappe.get_doc("File", {"file_url": doc.aadhaar_card})
        file_path = file_doc.get_full_path()

        # Read binary image
        with open(file_path, "rb") as f:
            image_bytes = f.read()

        # Convert image to Base64
        image_b64 = base64.b64encode(image_bytes).decode("utf-8")

        # Google Vision API endpoint
        url = f"https://vision.googleapis.com/v1/images:annotate?key={api_key}"

        # Request payload
        payload = {
            "requests": [
                {
                    "image": {"content": image_b64},
                    "features": [
                        {"type": "TEXT_DETECTION"}
                    ]
                }
            ]
        }

        # Call Google Vision
        response = requests.post(url, json=payload, timeout=120)
        response.raise_for_status()
        result = response.json()

        # Extract OCR text
        raw_text = ""
        responses = result.get("responses", [])

        if responses:
            full_text = responses[0].get("fullTextAnnotation", {})
            raw_text = full_text.get("text", "")

        # Save OCR result
        if raw_text:
            doc.db_set("ocr_raw_text", raw_text)
            doc.db_set("ocr_process_status", "Completed")
            doc.db_set(
                "ocr_process_log",
                "Google Vision OCR completed successfully."
            )
        else:
            doc.db_set("ocr_process_status", "Failed")
            doc.db_set(
                "ocr_process_log",
                "No text detected in the Aadhaar image."
            )

    except Exception:
        doc.db_set("ocr_process_status", "Failed")
        doc.db_set(
            "ocr_process_log",
            frappe.get_traceback()
        )
