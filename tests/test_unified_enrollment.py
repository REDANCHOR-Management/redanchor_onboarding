"""Fictional upload-to-Inactive-Employee regression, with no network or provider."""
from copy import deepcopy
from datetime import datetime
from io import BytesIO
from pathlib import Path
from types import ModuleType, SimpleNamespace
import sys
import unittest

from PIL import Image, ImageDraw, ImageFont


class Rejected(Exception):
    pass


class Row(dict):
    __getattr__ = dict.get
    __setattr__ = dict.__setitem__


class Record(Row):
    def check_permission(self, action):
        if self.get("allowed", True) is False:
            raise Rejected(action)

    def set(self, key, value):
        self[key] = value

    def db_set(self, values, value=None, **kwargs):
        self.update(values if isinstance(values, dict) else {values: value})

    def get_doc_before_save(self):
        return self.get("old")

    def get_content(self):
        return self.data

    def _get_missing_mandatory_fields(self):
        return [] if self.get("not_blank_native_field") else [("company", "Missing native company")]

    def insert(self):
        self.name = "SYNTHETIC-EMPLOYEE"
        EMPLOYEES[self.name] = self

    def save(self):
        approval.protect_employee_link(self)


class Cache:
    def __init__(self):
        self.storage = {}

    def set_value(self, key, value, expires_in_sec):
        self.storage[key] = deepcopy(value)

    def get_value(self, key):
        return deepcopy(self.storage.get(key))


INTAKES, EMPLOYEES, FILES = {}, {}, {}
TOPIC = "TASK3-SYNTHETIC"
frappe = ModuleType("frappe")
frappe.conf = {}
frappe.flags = {}
frappe.cache = Cache()
frappe.role = "HR Manager"
frappe.PermissionError = PermissionError
frappe.DoesNotExistError = KeyError
frappe.whitelist = lambda **options: lambda function: function
frappe.throw = lambda message, *args: (_ for _ in ()).throw(Rejected(message))
frappe.only_for = lambda role: None if frappe.role == role else frappe.throw("Denied")
frappe.get_roles = lambda: [frappe.role]


def get_doc(doctype, name, **kwargs):
    return {"Employee Intake Form": INTAKES, "Employee": EMPLOYEES, "File": FILES}[doctype][name]


def get_all(doctype, filters, **kwargs):
    if doctype == "File":
        return [file for file in FILES.values() if file.attached_to_name == filters["attached_to_name"]]
    return [Row(name=doc.name) for doc in INTAKES.values() if doc.get("custom_enrollment_review_ticket")]


frappe.get_doc = get_doc
frappe.get_all = get_all
frappe.new_doc = lambda *_: Record(flags=SimpleNamespace(), not_blank_native_field=True)
sys.modules["frappe"] = frappe
utils = ModuleType("frappe.utils")
utils.get_datetime = lambda value: datetime.fromisoformat(str(value))
sys.modules["frappe.utils"] = utils
worker = ModuleType("redanchor_onboarding.upload_trigger")
worker.require_worker = lambda: frappe.only_for("Scanner")
sys.modules[worker.__name__] = worker

from redanchor_onboarding import approval
from redanchor_onboarding import enrollment_documents as documents
from redanchor_onboarding import enrollment_bank as bank
from redanchor_onboarding import enrollment_ocr as ocr
from redanchor_onboarding import enrollment_review as review


def artifact(lines, fmt="PNG"):
    image = Image.new("RGB", (1080, 620), "white")
    painter = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("consola.ttf", 39)
    except OSError:
        font = ImageFont.truetype("DejaVuSansMono.ttf", 39)
    for index, line in enumerate(lines):
        painter.text((48, 30 + index * 54), line, font=font, fill="black")
    with BytesIO() as buffer:
        image.save(buffer, format=fmt)
        return buffer.getvalue()


def attachment(name, data, suffix, docname=TOPIC, private=1):
    file = Record(name=name, file_name=name+suffix, file_size=len(data), data=data,
                  attached_to_doctype="Employee Intake Form", attached_to_name=docname,
                  attached_to_field=documents.UPLOAD_AREA, is_private=private, file_url="/private/files/"+name+suffix,
                  modified=datetime(2026, 12, 24, 12))
    FILES[name] = file
    return file


class TestFictionalEnrollment(unittest.TestCase):
    def setUp(self):
        INTAKES.clear()
        EMPLOYEES.clear()
        FILES.clear()
        frappe.flags.clear()
        frappe.cache.storage.clear()
        frappe.role = "HR Manager"
        frappe.conf.update(redanchor_intake_approval_enabled=True, redanchor_unified_intake_enabled=True,
                           redanchor_enrollment_tessdata=str(Path("ocr-data").resolve()),
                           redanchor_enrollment_external_release={}, redanchor_enrollment_pcr_route_verified=False)
        self.doc = INTAKES[TOPIC] = Record(name=TOPIC, docstatus=0, modified=datetime(2026, 12, 24, 12),
                                         custom_offline_aadhaar_verified=1)
        self.doc.old = Row()
        self.date = str(self.doc.modified)
        self.photo = artifact(["AADHAAR FICTIONAL QA", "First Name: Mira", "Last Name: Example",
                               "DOB: 24/08/1994", "Gender: Female", "Address: 7 Sample Road",
                               "PIN Code: 123456", "Aadhaar Number: 2222 2222 2222"])
        self.bank = artifact(["BANK DOCUMENT FICTIONAL QA", "Account Holder Name: Mira Example",
                              "Account Number: 000123456789", "IFSC: ZZZZ0123456"], fmt="PDF")
        self.pan = artifact(["PERMANENT ACCOUNT NUMBER", "PAN Card Fictional QA", "PAN Number: ABCDE1234Z"], fmt="JPEG")
        attachment("fictional-photo", self.photo, ".png")
        attachment("fictional-cheque", self.bank, ".pdf")
        attachment("fictional-pan", self.pan, ".jpg")

    def complete_manual_fields(self):
        self.doc.update(custom_hr_first_name="Mira", custom_hr_full_dob="1994-08-24",
                        custom_hr_gender="Female", custom_intake_company="Fictional Company",
                        custom_intake_joining_date="2026-12-24", mobile_number="+12025550148",
                        custom_intake_client="Fictional Client", custom_intake_notice_days=0,
                        custom_intake_probation_days="90", custom_intake_permanent_address="Fictional street",
                        custom_intake_ctc=1, custom_intake_hours_per_shift=8, aadhaar_number="222222222222",
                        custom_enrollment_bank_holder="Mira Example", bank_account_number="000123456789",
                        ifsc_code="ZZZZ0123456", pan_number="ABCDE1234Z")

    def test_actual_local_ocr_and_inactive_create_now(self):
        for file in list(FILES.values()):
            documents.validate_unified_upload(file)
        scan = documents.scan_documents(TOPIC, self.date)
        self.assertEqual([x["type"] for x in scan["documents"]], ["aadhaar", "bank", "pan"], scan)
        self.assertEqual(scan["suggestions"]["first_name"], "Mira")
        self.assertEqual(scan["suggestions"]["last_name"], "Example")
        self.assertEqual(scan["suggestions"]["date_of_birth"], "1994-08-24")
        self.assertEqual(scan["suggestions"]["gender"], "Female")
        self.assertEqual(scan["suggestions"]["pin_code"], "123456")
        self.assertEqual(scan["suggestions"]["address"], "7 Sample Road")
        self.assertEqual(scan["suggestions"]["aadhaar_number"], "222222222222")
        self.assertEqual(scan["suggestions"]["account_holder"], "Mira Example")
        self.assertEqual(scan["suggestions"]["account_number"], "000123456789")
        self.assertEqual(scan["suggestions"]["ifsc"], "ZZZZ0123456")
        self.assertEqual(scan["suggestions"]["pan"], "ABCDE1234Z")
        self.assertTrue(scan["aadhaar_selected"])
        self.assertIsNone(scan["review_ticket"])
        self.assertNotIn("bank_account_number", self.doc)
        self.assertFalse(EMPLOYEES)
        self.complete_manual_fields()
        result = documents.create_enrollment_employee(TOPIC, self.date, "now")
        result_again = documents.create_enrollment_employee(TOPIC, self.date, "now")
        self.assertTrue(result["created"])
        self.assertFalse(result_again["created"])
        self.assertEqual(result["employee"], result_again["employee"])
        self.assertEqual(len(EMPLOYEES), 1)
        self.assertEqual(result["bank_status"], "Pending")
        self.assertFalse(result["pcr_available"])
        self.assertEqual(result["bank_revision"], result_again["bank_revision"])
        native = EMPLOYEES[result["employee"]]
        self.assertEqual(native.status, "Inactive")
        self.assertEqual(native.bank_ac_no, "000123456789")
        self.assertEqual(native.ifsc_code, "ZZZZ0123456")
        self.assertFalse(native.get("custom_bank_verified"))

    def test_required_private_photo_and_manual_bank_without_proof(self):
        self.complete_manual_fields()
        FILES.pop("fictional-cheque")
        with self.assertRaisesRegex(Rejected, "Aadhaar photo"):
            documents.create_enrollment_employee(TOPIC, self.date, "later")
        documents.confirm_aadhaar_photo(TOPIC, "fictional-photo", self.date)
        self.doc.ifsc_code = ""
        with self.assertRaisesRegex(Rejected, "account-holder"):
            documents.create_enrollment_employee(TOPIC, self.date, "later")
        self.doc.ifsc_code = "ZZZZ0123456"
        self.doc.pan_number = ""
        result = documents.create_enrollment_employee(TOPIC, self.date, "later")
        self.assertEqual(result["bank_status"], "Pending")
        self.assertIsNone(EMPLOYEES[result["employee"]].pan_number)

    def test_manual_flow_unchanged_with_feature_off_and_native_validation(self):
        self.complete_manual_fields()
        frappe.conf["redanchor_unified_intake_enabled"] = False
        result = approval.approve_and_create_employee(TOPIC, self.date)
        self.assertNotIn("bank_revision", result)
        self.assertEqual(EMPLOYEES[result["employee"]].status, "Inactive")
        self.doc.created_employee = None
        self.doc.custom_hr_full_dob = "1994"
        with self.assertRaisesRegex(Rejected, "full verified date"):
            approval.approve_and_create_employee(TOPIC, self.date)

    def test_file_scope_stale_form_and_conflicting_or_partial_ocr(self):
        liar = attachment("not-intake", self.photo, ".png", "different-intake")
        with self.assertRaises(ocr.ScanUnavailable):
            documents.private_bytes(liar.name, TOPIC)
        with self.assertRaisesRegex(Rejected, "changed"):
            documents.scan_documents(TOPIC, "2026-01-01")
        mock_pages = [[("AADHAAR", 99), ("DOB: 1994", 99), ("First Name: Mira", 99)],
                      [("AADHAAR", 99), ("First Name: Ana", 99), ("Last Name: Low", 40)]]
        result = ocr.scan_batch([("front", b"1"), ("back", b"2")],
                                lambda data: [mock_pages[int(data) - 1]])
        self.assertEqual(result["suggestions"], {})
        self.assertEqual(result["uncertain"], ["first_name"])
        self.assertIsNone(ocr.normalize_field("ifsc", "ZZZZOTEST67"))

    def test_provider_projection_and_stale_bank_check(self):
        self.complete_manual_fields()
        documents.confirm_aadhaar_photo(TOPIC, "fictional-photo", self.date)
        result = documents.create_enrollment_employee(TOPIC, self.date, "later")
        employee = EMPLOYEES[result["employee"]]
        self.assertTrue(employee.custom_enrollment_bank_revision)
        employee.old = Row(employee)
        employee.custom_bank_verified = 1
        employee.ifsc_code = "ZZZZ0TEST01"
        bank.invalidate_edited_bank_details(employee)
        self.assertNotEqual(employee.custom_enrollment_bank_revision, result["bank_revision"])
        self.assertEqual(employee.custom_bank_verified, 0)
        data = {"first_name": "Mira", "date_of_birth": "1994-08-24", "address": "7 Sample Road",
                "aadhaar_number": "222222222222", "account_number": "000123456789", "pan": "ABCDE1234Z"}
        self.assertIsNone(review.stage_review(self.doc, data))
        sheet = review.reduced_field_sheet(data)
        self.assertEqual(set(sheet["fields"]), set(review.FIELDS))
        self.assertNotIn("address", sheet["fields"])
        self.assertEqual(sheet["fields"]["first_name"], "Mira")
        data = dict.fromkeys(review.FIELDS)
        data["first_name"] = "invented"
        data["date_of_birth"] = "1994-08-24"
        self.assertEqual(review.corroborated_fields(sheet["fields"], data), {"date_of_birth": "1994-08-24"})

    def test_private_worker_reduces_once_and_never_uses_results_after_edit(self):
        frappe.conf["redanchor_enrollment_external_release"] = dict.fromkeys(review.RELEASE_REQUIREMENTS, True)
        ticket = review.stage_review(self.doc, {"first_name": "Mira", "account_number": "000123456789"})
        self.assertTrue(ticket)
        frappe.role = "Scanner"
        item = review.claim_field_sheet()
        self.assertTrue(item["image"].startswith("iVBOR"))
        self.assertIsNone(review.claim_field_sheet())
        model = dict.fromkeys(review.FIELDS)
        model["first_name"] = "Mira"
        self.doc.modified = datetime(2026, 12, 24, 13)
        self.assertFalse(review.finish_field_sheet(ticket, model)["saved"])
        frappe.role = "HR Manager"
        self.assertEqual(review.read_field_sheet_result(TOPIC, ticket)["phase"], "Unavailable")


if __name__ == "__main__":
    unittest.main()
