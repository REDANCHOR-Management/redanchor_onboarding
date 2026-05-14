import base64
import re
from datetime import datetime

import frappe
import requests


@frappe.whitelist()
def process_employee_intake(docname):
    """
    Read Aadhaar Card FRONT from Employee Intake Form,
    send it to Google Vision API,
    and automatically extract:
    - Candidate Full Name
    - First Name
    - Middle Name
    - Last Name
    - Aadhaar Number
    - Gender
    - Date of Birth (if full DOB exists)
    - Aadhaar Birth Year
    """

    doc = frappe.get_doc("Employee Intake Form", docname)

    try:
        # --------------------------------------------------
        # 1. Mark OCR as Processing
        # --------------------------------------------------
        doc.db_set("ocr_process_status", "Processing")
        doc.db_set("ocr_process_log", "Starting Google Vision OCR...")

        # --------------------------------------------------
        # 2. Validate Aadhaar Attachment
        # --------------------------------------------------
        if not doc.aadhaar_card:
            doc.db_set("ocr_process_status", "Failed")
            doc.db_set(
                "ocr_process_log",
                "Aadhaar Card FRONT not attached."
            )
            return

        # --------------------------------------------------
        # 3. Read Google Vision API Key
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
        # 4. Read Attached File
        # --------------------------------------------------
        file_doc = frappe.get_doc("File", {"file_url": doc.aadhaar_card})
        file_path = file_doc.get_full_path()

        with open(file_path, "rb") as f:
            image_bytes = f.read()

        # --------------------------------------------------
        # 5. Convert Image to Base64
        # --------------------------------------------------
        image_b64 = base64.b64encode(image_bytes).decode("utf-8")

        # --------------------------------------------------
        # 6. Prepare Google Vision Request
        # --------------------------------------------------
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

        # --------------------------------------------------
        # 7. Call Google Vision API
        # --------------------------------------------------
        response = requests.post(
            url,
            json=payload,
            timeout=120
        )
        response.raise_for_status()

        result = response.json()

        # --------------------------------------------------
        # 8. Extract Raw OCR Text
        # --------------------------------------------------
        raw_text = ""

        responses = result.get("responses", [])

        if responses:
            full_text = responses[0].get(
                "fullTextAnnotation",
                {}
            )
            raw_text = full_text.get("text", "")

        # --------------------------------------------------
        # 9. Process OCR Output
        # --------------------------------------------------
        if raw_text:
            # Save full OCR text
            doc.db_set("ocr_raw_text", raw_text)

            # Split into non-empty lines
            lines = [
                line.strip()
                for line in raw_text.splitlines()
                if line.strip()
            ]

            # ----------------------------------------------
            # Extract Aadhaar Number
            # ----------------------------------------------
            aadhaar_match = re.search(
                r"\b\d{4}\s\d{4}\s\d{4}\b",
                raw_text
            )

            if aadhaar_match:
                doc.db_set(
                    "aadhaar_number",
                    aadhaar_match.group(0).replace(" ", "")
                )

            # ----------------------------------------------
            # Extract Gender
            # ----------------------------------------------
            if "Male" in raw_text:
                doc.db_set("gender", "Male")
            elif "Female" in raw_text:
                doc.db_set("gender", "Female")
            elif "Other" in raw_text:
                doc.db_set("gender", "Other")

            # ----------------------------------------------
            # Extract Full DOB (DD/MM/YYYY)
            # ----------------------------------------------
            dob_match = re.search(
                r"\b(\d{2}/\d{2}/\d{4})\b",
                raw_text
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
                # ------------------------------------------
                # Extract Year of Birth
                # ------------------------------------------
                yob_match = re.search(
                    r"(?:Year of Birth|Birth Year)\s*[:\-]?\s*(\d{4})",
                    raw_text,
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

            # ----------------------------------------------
            # Extract Candidate Name
            # ----------------------------------------------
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
                # Skip Gujarati script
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

                candidate_name = line.strip()
                break

            # ----------------------------------------------
            # Split Name
            # ----------------------------------------------
            if candidate_name:
                doc.db_set(
                    "candidate_full_name",
                    candidate_name
                )

                parts = candidate_name.split()

                if len(parts) >= 1:
                    doc.db_set(
                        "first_name",
                        parts[0]
                    )

                if len(parts) == 2:
                    doc.db_set(
                        "middle_name",
                        ""
                    )
                    doc.db_set(
                        "last_name",
                        parts[1]
                    )

                elif len(parts) >= 3:
                    doc.db_set(
                        "middle_name",
                        " ".join(parts[1:-1])
                    )
                    doc.db_set(
                        "last_name",
                        parts[-1]
                    )

            # ----------------------------------------------
            # Default Verification Status
            # ----------------------------------------------
            if not doc.ocr_verification_status:
                doc.db_set(
                    "ocr_verification_status",
                    "Verified"
                )

            if not doc.ocr_confidence_notes:
                doc.db_set(
                    "ocr_confidence_notes",
                    "Aadhaar details extracted successfully."
                )

            # ----------------------------------------------
            # Final Success Status
            # ----------------------------------------------
            doc.db_set(
                "ocr_process_status",
                "Completed"
            )
            doc.db_set(
                "ocr_process_log",
                "Google Vision OCR and Aadhaar parsing completed successfully."
            )

        else:
            # No text detected
            doc.db_set(
                "ocr_process_status",
                "Failed"
            )
            doc.db_set(
                "ocr_process_log",
                "No text detected in the Aadhaar image."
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
