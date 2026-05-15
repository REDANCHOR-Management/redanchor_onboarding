import base64
import re
from datetime import datetime

import frappe
import requests


def image_to_text(file_url, api_key):
    if not file_url:
        return ""

    file_doc = frappe.get_doc("File", {"file_url": file_url})
    file_path = file_doc.get_full_path()

    with open(file_path, "rb") as f:
        image_bytes = f.read()

    image_b64 = base64.b64encode(image_bytes).decode("utf-8")

    url = "https://vision.googleapis.com/v1/images:annotate?key={}".format(api_key)

    payload = {
        "requests": [{
            "image": {"content": image_b64},
            "features": [{"type": "TEXT_DETECTION"}]
        }]
    }

    response = requests.post(url, json=payload, timeout=120)
    response.raise_for_status()

    result = response.json()
    responses = result.get("responses", [])
    if not responses:
        return ""

    full_text = responses[0].get("fullTextAnnotation", {})
    return full_text.get("text", "")


def extract_bank_name(text):
    text_upper = text.upper()
    known_banks = [
        "STATE BANK OF INDIA",
        "SBI",
        "HDFC BANK",
        "ICICI BANK",
        "AXIS BANK",
        "KOTAK MAHINDRA BANK",
        "BANK OF BARODA",
        "PUNJAB NATIONAL BANK",
        "UNION BANK OF INDIA",
        "CANARA BANK",
        "INDIAN BANK",
        "IDFC FIRST BANK",
        "INDUSIND BANK",
        "YES BANK",
        "AU SMALL FINANCE BANK",
    ]

    for bank in known_banks:
        if bank in text_upper:
            if bank == "SBI":
                return "STATE BANK OF INDIA"
            return bank

    return ""


@frappe.whitelist()
def process_employee_intake(docname):
    doc = frappe.get_doc("Employee Intake Form", docname)

    try:
        doc.db_set("ocr_process_status", "Processing")
        doc.db_set("ocr_process_log", "Starting Google Vision OCR...")

        settings = frappe.get_doc("OCR Settings")
        api_key = settings.get_password("google_vision_api_key")

        if not api_key:
            doc.db_set("ocr_process_status", "Failed")
            doc.db_set("ocr_process_log", "Google Vision API key not found.")
            return

        if not doc.aadhaar_card:
            doc.db_set("ocr_process_status", "Failed")
            doc.db_set("ocr_process_log", "Aadhaar Card FRONT not attached.")
            return

        front_text = image_to_text(doc.aadhaar_card, api_key)

        if not front_text:
            doc.db_set("ocr_process_status", "Failed")
            doc.db_set("ocr_process_log", "No text detected in Aadhaar FRONT.")
            return

        combined_sections = ["===== AADHAAR FRONT =====", front_text]

        lines = [line.strip() for line in front_text.splitlines() if line.strip()]

        aadhaar_match = re.search(r"\\b\\d{4}\\s\\d{4}\\s\\d{4}\\b", front_text)
        if aadhaar_match:
            doc.db_set("aadhaar_number", aadhaar_match.group(0).replace(" ", ""))

        if "Male" in front_text:
            doc.db_set("gender", "Male")
        elif "Female" in front_text:
            doc.db_set("gender", "Female")
        elif "Other" in front_text:
            doc.db_set("gender", "Other")

        dob_match = re.search(r"\\b(\\d{2}/\\d{2}/\\d{4})\\b", front_text)
        if dob_match:
            dob_obj = datetime.strptime(dob_match.group(1), "%d/%m/%Y").date()
            doc.db_set("date_of_birth", dob_obj)
            doc.db_set("aadhaar_birth_year", dob_obj.year)
        else:
            yob_match = re.search(
                r"(?:Year of Birth|Birth Year)\\s*[:\\-]?\\s*(\\d{4})",
                front_text,
                re.IGNORECASE,
            )
            if yob_match:
                doc.db_set("aadhaar_birth_year", int(yob_match.group(1)))
                doc.db_set("ocr_verification_status", "Needs Correction")
                doc.db_set(
                    "ocr_confidence_notes",
                    "Only Year of Birth found on Aadhaar. Please verify and enter full Date of Birth manually."
                )

        excluded_phrases = [
            "GOVERNMENT OF INDIA", "Government of India", "Year of Birth",
            "Date of Birth", "DOB", "Male", "Female", "Other", "Aadhaar"
        ]

        candidate_name = None
        for line in lines:
            if any("\\u0A80" <= ch <= "\\u0AFF" for ch in line):
                continue
            if any(ch.isdigit() for ch in line):
                continue
            if any(phrase in line for phrase in excluded_phrases):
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
                doc.db_set("middle_name", " ".join(parts[1:-1]).upper())
                doc.db_set("last_name", parts[-1].upper())

        if doc.aadhaar_card_back:
            back_text = image_to_text(doc.aadhaar_card_back, api_key)
            if back_text:
                combined_sections += ["", "===== AADHAAR BACK =====", back_text]

                relation_match = re.search(
                    r"(?:S/O|W/O|D/O|C/O)\\s+([A-Z ]+)",
                    back_text.upper(),
                )
                if relation_match:
                    relation_name = relation_match.group(1).split("\\n")[0].strip()
                    if relation_name:
                        doc.db_set("middle_name", relation_name.upper())

                address_lines = []
                for line in back_text.splitlines():
                    upper_line = line.strip().upper()
                    if not upper_line:
                        continue
                    if ("ADDRESS" in upper_line or
                        "UNIQUE IDENTIFICATION AUTHORITY" in upper_line or
                        "VID" in upper_line or
                        "WWW.UIDAI.GOV.IN" in upper_line or
                        "HELP" in upper_line):
                        continue
                    if re.match(r"^(S/O|W/O|D/O|C/O)\\b", upper_line):
                        continue
                    address_lines.append(upper_line)

                if address_lines:
                    doc.db_set("aadhaar_address", "\\n".join(address_lines))

        if doc.pan_card:
            pan_text = image_to_text(doc.pan_card, api_key)
            if pan_text:
                combined_sections += ["", "===== PAN CARD =====", pan_text]
                pan_match = re.search(
                    r"\\b[A-Z]{5}[0-9]{4}[A-Z]\\b",
                    pan_text.upper(),
                )
                if pan_match:
                    doc.db_set("pan_number", pan_match.group(0))

        if doc.bank_passbook__cancelled_cheque:
            bank_text = image_to_text(doc.bank_passbook__cancelled_cheque, api_key)
            if bank_text:
                combined_sections += ["", "===== BANK DOCUMENT =====", bank_text]

                ifsc_match = re.search(
                    r"\\b[A-Z]{4}0[A-Z0-9]{6}\\b",
                    bank_text.upper(),
                )
                if ifsc_match:
                    doc.db_set("ifsc_code", ifsc_match.group(0))

                account_matches = re.findall(r"\\b\\d{9,18}\\b", bank_text)
                if account_matches:
                    doc.db_set("bank_account_number", max(account_matches, key=len))

                bank_name = extract_bank_name(bank_text)
                if bank_name:
                    doc.db_set("bank_name", bank_name.upper())

        doc.db_set("ocr_raw_text", "\\n".join(combined_sections))

        if not doc.ocr_verification_status:
            doc.db_set("ocr_verification_status", "Verified")

        if not doc.ocr_confidence_notes:
            doc.db_set(
                "ocr_confidence_notes",
                "Aadhaar, PAN and Bank details extracted successfully."
            )

        doc.db_set("ocr_process_status", "Completed")
        doc.db_set(
            "ocr_process_log",
            "Google Vision OCR and document parsing completed successfully."
        )


        # --------------------------------------------------
        # Salary Slip OCR (Optional)
        # --------------------------------------------------
        if doc.latest_salary_slip:
            salary_text = image_to_text(
                doc.latest_salary_slip,
                api_key
            )

            if salary_text:
                salary_upper = salary_text.upper()

                # Extract UAN Number (12 digits)
                uan_match = re.search(
                    r"(?:UAN|UNIVERSAL ACCOUNT NUMBER)\D*(\d{12})",
                    salary_upper
                )

                if not uan_match:
                    uan_match = re.search(
                        r"\b\d{12}\b",
                        salary_upper
                    )

                if uan_match:
                    doc.db_set(
                        "uan_number",
                        uan_match.group(1)
                    )

                # Extract ESIC Number (17 digits)
                esic_match = re.search(
                    r"(?:ESIC|IP NUMBER|INSURANCE NUMBER)\D*(\d{17})",
                    salary_upper
                )

                if not esic_match:
                    esic_match = re.search(
                        r"\b\d{17}\b",
                        salary_upper
                    )

                if esic_match:
                    doc.db_set(
                        "esic_number",
                        esic_match.group(1)
                    )

    except Exception:
        doc.db_set("ocr_process_status", "Failed")
        doc.db_set("ocr_process_log", frappe.get_traceback())
