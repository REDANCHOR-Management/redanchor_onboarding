import base64
import json
import re

import frappe
import requests


TARGET_FIELDS = [
    "candidate_full_name",
    "first_name",
    "middle_name",
    "last_name",
    "gender",
    "date_of_birth",
    "aadhaar_birth_year",
    "aadhaar_number",
    "aadhaar_address",
    "pan_number",
    "bank_name",
    "bank_account_number",
    "ifsc_code",
    "uan_number",
    "esic_number",
    "ocr_verification_status",
    "ocr_confidence_notes",
]


def image_to_text(file_url, api_key):
    if not file_url:
        return ""

    file_doc = frappe.get_doc("File", {"file_url": file_url})

    with open(file_doc.get_full_path(), "rb") as f:
        image_b64 = base64.b64encode(f.read()).decode("utf-8")

    response = requests.post(
        f"https://vision.googleapis.com/v1/images:annotate?key={api_key}",
        json={
            "requests": [
                {
                    "image": {"content": image_b64},
                    "features": [{"type": "TEXT_DETECTION"}],
                }
            ]
        },
        timeout=120,
    )
    response.raise_for_status()

    data = response.json()
    responses = data.get("responses", [])

    if not responses:
        return ""

    return responses[0].get("fullTextAnnotation", {}).get("text", "")


def call_openai(ocr_text, feedback_notes="", current_values=None):
    if current_values is None:
        current_values = {}

    ai_enabled = frappe.db.get_single_value(
        "OpenAI Settings",
        "ai_enabled"
    )

    model = frappe.db.get_single_value(
        "OpenAI Settings",
        "openai_model"
    ) or "gpt-5-mini"

    # openai_api_key field should be Data type
    api_key = frappe.db.get_single_value(
        "OpenAI Settings",
        "openai_api_key"
    )

    if not ai_enabled:
        raise Exception("AI is disabled in OpenAI Settings.")

    if not api_key:
        raise Exception("OpenAI API key not found in OpenAI Settings.")

    current_values_json = json.dumps(
        current_values,
        indent=2,
        ensure_ascii=False,
        default=str
    )

    prompt = f"""
Extract employee onboarding data from the OCR text below.

IMPORTANT:
- The HR team may have manually corrected some fields.
- Treat the current field values as VERIFIED TRUTH wherever they are not blank.
- Apply the HR feedback notes carefully.
- Remove any leading relationship information such as S/O, W/O, D/O and C/O and the related person's name from the Aadhaar address.
- If the IFSC code appears invalid or uncertain, return null and mention manual verification in ocr_confidence_notes.

Return ONLY valid JSON with these exact keys:
candidate_full_name
first_name
middle_name
last_name
gender
date_of_birth
aadhaar_birth_year
aadhaar_number
aadhaar_address
pan_number
bank_name
bank_account_number
ifsc_code
uan_number
esic_number
ocr_verification_status
ocr_confidence_notes

Rules:
1. Use UPPERCASE for all names and addresses.
2. date_of_birth must be in YYYY-MM-DD format, or null.
3. aadhaar_number must contain exactly 12 digits without spaces.
4. PAN must be uppercase.
5. Return null for unknown values.
6. Use "Verified" if extraction is reliable, otherwise "Needs Correction".
7. Use father's/husband's name as middle_name when clearly available.
8. Ignore words like DISTRICT, STATE, PIN CODE and ADDRESS as candidate names.
9. Select the bank account number associated with labels like ACCOUNT NO, A/C NUMBER and ACCOUNT NUMBER.

HR FEEDBACK NOTES:
{feedback_notes}

CURRENT VERIFIED FIELD VALUES:
{current_values_json}

OCR TEXT:
{ocr_text}
"""

    response = requests.post(
        "https://api.openai.com/v1/responses",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json={
            "model": model,
            "input": prompt,
        },
        timeout=180,
    )
    response.raise_for_status()

    result = response.json()

    output_text = ""

    for item in result.get("output", []):
        if item.get("type") == "message":
            for content in item.get("content", []):
                if content.get("type") == "output_text":
                    output_text += content.get("text", "")

    if not output_text:
        raise Exception("No output text returned from OpenAI.")

    output_text = re.sub(
        r"^```json\\s*",
        "",
        output_text.strip(),
        flags=re.IGNORECASE,
    )
    output_text = re.sub(r"^```\\s*", "", output_text.strip())
    output_text = re.sub(r"\\s*```$", "", output_text.strip())

    parsed = json.loads(output_text)

    return output_text, parsed


def set_if_present(doc, fieldname, value):
    if value is None:
        return

    if not doc.meta.has_field(fieldname):
        return

    if isinstance(value, str):
        value = value.strip()
        if not value:
            return

    doc.db_set(fieldname, value)


@frappe.whitelist()
def process_employee_intake(docname):
    doc = frappe.get_doc("Employee Intake Form", docname)

    try:
        doc.db_set("ocr_process_status", "Processing")
        doc.db_set(
            "ocr_process_log",
            "Running Google Vision OCR and OpenAI extraction..."
        )

        ocr_settings = frappe.get_doc("OCR Settings")
        vision_api_key = ocr_settings.get_password(
            "google_vision_api_key",
            raise_exception=False
        )

        if not vision_api_key:
            raise Exception("Google Vision API key not found in OCR Settings.")

        documents = [
            ("AADHAAR FRONT", doc.aadhaar_card),
            ("AADHAAR BACK", doc.aadhaar_card_back),
            ("PAN CARD", doc.pan_card),
            ("BANK DOCUMENT", doc.bank_passbook__cancelled_cheque),
            ("SALARY SLIP", doc.latest_salary_slip),
        ]

        parts = []

        for label, file_url in documents:
            if file_url:
                text = image_to_text(file_url, vision_api_key)
                if text:
                    parts.append(f"===== {label} =====\n{text}")

        if not parts:
            raise Exception(
                "No OCR text could be extracted from uploaded documents."
            )

        combined_ocr = "\n\n".join(parts)

        set_if_present(doc, "ocr_raw_text", combined_ocr)

        feedback_notes = doc.get("ai_feedback_notes") or ""

        current_values = {}
        for fieldname in TARGET_FIELDS:
            if fieldname in ("ocr_verification_status", "ocr_confidence_notes"):
                continue
            current_values[fieldname] = doc.get(fieldname)

        ai_output_json, ai_data = call_openai(
            combined_ocr,
            feedback_notes,
            current_values
        )

        set_if_present(doc, "ai_output_json", ai_output_json)
        set_if_present(
            doc,
            "ai_processing_log",
            "AI extraction completed successfully."
        )
        set_if_present(doc, "final_verified_json", ai_output_json)

        for fieldname in TARGET_FIELDS:
            if fieldname in ai_data:
                set_if_present(doc, fieldname, ai_data.get(fieldname))

        doc.db_set("ocr_process_status", "Completed")
        doc.db_set(
            "ocr_process_log",
            "Google Vision OCR and OpenAI extraction completed successfully."
        )

    except Exception:
        traceback = frappe.get_traceback()
        set_if_present(doc, "ai_processing_log", traceback)
        doc.db_set("ocr_process_status", "Failed")
        doc.db_set("ocr_process_log", traceback)
