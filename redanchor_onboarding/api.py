# Replace the contents of:
# redanchor_onboarding/redanchor_onboarding/api.py

import base64
import re
from datetime import datetime

import frappe
import requests


def image_to_text(file_url, api_key):
    """
    Read a file from ERPNext storage and return OCR text using Google Vision.
    """
    if not file_url:
        return ""

    file_doc = frappe.get_doc("File", {"file_url": file_url})
    file_path = file_doc.get_full_path()

    with open(file_path, "rb") as f:
        image_bytes = f.read()

    image_b64 = base64.b64encode(image_bytes).decode("utf-8")

    url = (
        "https://vision.googleapis.com/v1/images:annotate"
        f"?key={api_key}"
    )

    payload = {
        "requests": [
            {
                "image": {
                    "content": image_b64
                },
                "features": [
                    {
                        "type": "TEXT_DETECTION"
                    }
                ]
            }
        ]
    }

    response = requests.post(
        url,
        json=payload,
        timeout=120
    )
    response.raise_for_status()

    result = response.json()

    responses = result.get("responses", [])
    if not responses:
        return ""

    full_text = responses[0].get("fullTextAnnotation", {})
    return full_text.get("text", "")


@frappe.whitelist()
def process_employee_intake(docname):
    """
    Process Employee Intake Form using:
    - Aadhaar Front OCR
    - Aadhaar Back OCR
    - Automatic parsing of identity and address details
    """

    doc = frappe.get_doc("Employee Intake Form", docname)

    try:
        # --------------------------------------------------
        # 1. Start Processing
        # --------------------------------------------------
        doc.db_set("ocr_process_status", "Processing")
        doc.db_set("ocr_process_log", "Starting Google Vision OCR...")

        # --------------------------------------------------
        # 2. Read Google Vision API Key
        # --------------------------------------------------
        settings = frappe.get_doc("OCR Settings")
        api_key = settings.get_password("google_vision_api_key")

        if not api_key:
            doc.db_set("ocr_process_status", "Failed")
            doc.db_set(
                "ocr_process_log",
                "Google Vision API key not found."
            )
            return

        # --------------------------------------------------
        # 3. OCR Aadhaar Front
        # --------------------------------------------------
        if not doc.aadhaar_card:
            doc.db_set("ocr_process_status", "Failed")
            doc.db_set(
                "ocr_process_log",
                "Aadhaar Card FRONT not attached."
            )
            return

        front_text = image_to_text(doc.aadhaar_card, api_key)

        if not front_text:
            doc.db_set("ocr_process_status", "Failed")
            doc.db_set(
                "ocr_process_log",
                "No text detected in Aadhaar FRONT."
            )
            return

        # Save front OCR text initially
        doc.db_set("ocr_raw_text", front_text)

        # --------------------------------------------------
        # 4. Parse Aadhaar Front
        # --------------------------------------------------
        lines = [
            line.strip()
            for line in front_text.splitlines()
            if line.strip()
        ]

        # Aadhaar Number
        aadhaar_match = re.search(
            r"\b\d{4}\s\d{4}\s\d{4}\b",
            front_text
        )
        if aadhaar_match:
            doc.db_set(
                "aadhaar_number",
                aadhaar_match.group(0).replace(" ", "")
            )

        # Gender
        if "Male" in front_text:
            doc.db_set("gender", "Male")
        elif "Female" in front_text:
            doc.db_set("gender", "Female")
        elif "Other" in front_text:
            doc.db_set("gender", "Other")

        # Full DOB
        dob_match = re.search(
            r"\b(\d{2}/\d{2}/\d{4})\b",
            front_text
        )

        if dob_match:
            dob_str = dob_match.group(1)
            dob_obj = datetime.strptime(
                dob_str,
                "%d/%m/%Y"
            ).date()

            doc.db_set("date_of_birth", dob_obj)
            doc.db_set("aadhaar_birth_year", dob_obj.year)

        else:
            # Year of Birth
            yob_match = re.search(
                r"(?:Year of Birth|Birth Year)\s*[:\-]?\s*(\d{4})",
                front_text,
                re.IGNORECASE
            )

            if yob_match:
                doc.db_set(
                    "aadhaar_birth_year",
                    int(yob_match.group(1))
                )

                doc.db_set(
                    "ocr_verification_status",
                    "Needs Correction"
                )

                doc.db_set(
                    "ocr_confidence_notes",
                    "Only Year of Birth found on Aadhaar. "
                    "Please verify and enter full Date of Birth manually."
                )

        # Candidate Name
        excluded_phrases = [
            "GOVERNMENT OF INDIA",
            "Government of India",
            "Year of Birth",
            "Date of Birth",
            "DOB",
            "Male",
            "Female",
            "Other",
            "Aadhaar",
        ]

        candidate_name = None

        for line in lines:
            # Skip Gujarati characters
            if any("\u0A80" <= ch <= "\u0AFF" for ch in line):
                continue

            # Skip lines containing digits
            if any(ch.isdigit() for ch in line):
                continue

            # Skip standard headings
            if any(
                phrase in line
                for phrase in excluded_phrases
            ):
                continue

            candidate_name = line.strip().upper()
            break

        if candidate_name:
            doc.db_set("candidate_full_name", candidate_name)

            parts = candidate_name.split()

            if len(parts) >= 1:
                doc.db_set("first_name", parts[0])

            if len(parts) == 2:
                doc.db_set("middle_name", "")
                doc.db_set("last_name", parts[1])

            elif len(parts) >= 3:
                doc.db_set(
                    "middle_name",
                    " ".join(parts[1:-1]).upper()
                )
                doc.db_set(
                    "last_name",
                    parts[-1].upper()
                )

        # --------------------------------------------------
        # 5. OCR Aadhaar Back (Optional)
        # --------------------------------------------------
        back_text = ""

        if doc.aadhaar_card_back:
            back_text = image_to_text(
                doc.aadhaar_card_back,
                api_key
            )

        # Combine raw text for reference
        if back_text:
            combined_text = (
                "===== AADHAAR FRONT =====\n"
                + front_text
                + "\n\n===== AADHAAR BACK =====\n"
                + back_text
            )
            doc.db_set("ocr_raw_text", combined_text)

            # ----------------------------------------------
            # Extract Middle Name from S/O, W/O, D/O, C/O
            # ----------------------------------------------
            relation_match = re.search(
                r"(?:S/O|W/O|D/O|C/O)\s+([A-Z ]+)",
                back_text.upper()
            )

            if relation_match:
                relation_name = (
                    relation_match.group(1)
                    .split("\n")[0]
                    .strip()
                )

                if relation_name:
                    doc.db_set(
                        "middle_name",
                        relation_name.upper()
                    )

            # ----------------------------------------------
            # Extract Address
            # ----------------------------------------------
            address_lines = []

            for line in back_text.splitlines():
                clean_line = line.strip()

                if not clean_line:
                    continue

                upper_line = clean_line.upper()

                # Skip common headings
                if (
                    "ADDRESS" in upper_line
                    or "UNIQUE IDENTIFICATION AUTHORITY" in upper_line
                    or "VID" in upper_line
                    or "WWW.UIDAI.GOV.IN" in upper_line
                    or "HELP" in upper_line
                ):
                    continue

                # Skip relationship line
                if re.match(
                    r"^(S/O|W/O|D/O|C/O)\b",
                    upper_line
                ):
                    continue

                address_lines.append(upper_line)

            if address_lines:
                doc.db_set(
                    "aadhaar_address",
                    "\n".join(address_lines)
                )

        # --------------------------------------------------
        # 6. Default Verification Status
        # --------------------------------------------------
        if not doc.ocr_verification_status:
            doc.db_set(
                "ocr_verification_status",
                "Verified"
            )

        if not doc.ocr_confidence_notes:
            doc.db_set(
                "ocr_confidence_notes",
                "Aadhaar front and back details extracted successfully."
            )

        # --------------------------------------------------
        # 7. Final Success Status
        # --------------------------------------------------
        doc.db_set(
            "ocr_process_status",
            "Completed"
        )
        doc.db_set(
            "ocr_process_log",
            "Google Vision OCR and Aadhaar parsing completed successfully."
        )

    except Exception:
        doc.db_set(
            "ocr_process_status",
            "Failed"
        )
        doc.db_set(
            "ocr_process_log",
            frappe.get_traceback()
        )
