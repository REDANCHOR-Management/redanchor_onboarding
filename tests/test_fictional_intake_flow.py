"""Upload through approval in an isolated transaction double."""
import datetime
import hashlib
import sys
import types
import unittest
from unittest.mock import Mock

INTAKE = "Employee Intake Form"
STAMP = datetime.datetime(2026, 12, 18, 8)
PNG = bytes.fromhex("89504e470d0a1a0a") + b"year-only mock fixture"


class Refused(Exception):
    pass


class Document(dict):
    def __getattr__(self, name):
        return self.get(name)

    def __setattr__(self, name, value):
        self[name] = value

    def check_permission(self, permission):
        assert permission in ("read", "write")

    def db_set(self, values, value=None):
        changes = values if isinstance(values, dict) else {values: value}
        self.update(changes)
        self.modified += datetime.timedelta(microseconds=1)
        stored = self.get("_stored")
        if stored is not None:
            stored.update(changes)
            stored.modified = self.modified


class FictionalIntakeFlow(unittest.TestCase):
    def setUp(self):
        self.addCleanup(self.restore_modules)
        self.original = {name: sys.modules.get(name) for name in
                         ("frappe", "frappe.utils", "approval", "upload_trigger")}
        frappe = types.ModuleType("frappe")
        frappe.utils = types.ModuleType("frappe.utils")
        frappe.utils.get_datetime = datetime.datetime.fromisoformat
        frappe.whitelist = lambda **options: lambda function: function
        frappe.flags = {}
        frappe.PermissionError = Refused
        frappe.throw = Mock(side_effect=Refused)
        frappe.conf = {
            "redanchor_scan_enabled": True,
            "redanchor_scan_worker": "worker@example.invalid",
            "redanchor_scan_approved_digests": [hashlib.sha256(PNG).hexdigest()],
            "redanchor_intake_approval_enabled": True,
        }
        frappe.session = types.SimpleNamespace(user="hr@example.invalid")
        frappe.get_roles = lambda: ["HR Manager"] if frappe.session.user == "hr@example.invalid" else []
        frappe.only_for = lambda role: None if role in frappe.get_roles() else frappe.throw("Role denied")
        sys.modules["frappe"] = frappe
        sys.modules["frappe.utils"] = frappe.utils
        sys.modules.pop("approval", None)
        sys.modules.pop("upload_trigger", None)
        import approval
        import upload_trigger
        self.approval = approval
        self.scan = upload_trigger
        draft = Document(name="Fictional Intake", docstatus=0, modified=STAMP,
                         verification_status="Pending", custom_hr_first_name="Fictional",
                         custom_hr_gender="Other", custom_intake_company="Fictional Company",
                         custom_intake_joining_date="2026-12-01", mobile_number="fictional",
                         custom_intake_client="Fictional Client", custom_intake_notice_days=1,
                         custom_intake_probation_days="1", custom_intake_permanent_address="Fictional Address",
                         custom_intake_ctc=1, custom_intake_hours_per_shift=8)
        stored = Document(draft)
        draft._stored = stored
        draft.get_doc_before_save = lambda: stored

        def save():
            approval.protect_employee_link(draft)
            upload_trigger.protect_scan_metadata(draft)
            stored.update(draft)

        draft.save = save
        file = Document(name="Fictional File", attached_to_doctype=INTAKE, attached_to_name=draft.name,
                        attached_to_field=upload_trigger.SCAN_FIELD, is_private=True,
                        file_url="/private/files/fictional-year-only.png", file_size=len(PNG), get_content=lambda: PNG)
        employee = Document(name="MOCK-EMPLOYEE", _get_missing_mandatory_fields=lambda: [], insert=Mock())
        lookup = {(INTAKE, draft.name): draft, ("File", file.name): file, ("Employee", employee.name): employee}
        frappe.get_doc = lambda doctype, name, **kw: lookup[doctype, name]
        frappe.get_list = lambda *args, **kw: [draft] if draft.custom_scan_status == "Queued" else []
        frappe.new_doc = lambda name: employee
        self.frappe, self.draft, self.file, self.employee = frappe, draft, file, employee

    def restore_modules(self):
        for name, module in self.original.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module

    def test_upload_claim_review_missing_fields_and_idempotent_approval(self):
        draft = self.draft
        self.scan.queue_scan_copy(self.file)
        self.assertEqual(draft.custom_scan_status, "Queued")
        self.frappe.session.user = "worker@example.invalid"
        claim = self.scan.claim_scan()
        self.assertIsNone(self.scan.claim_scan())
        self.assertEqual(claim["sha256"], hashlib.sha256(PNG).hexdigest())
        self.assertEqual(self.scan.finish_scan(claim["name"], claim["sha256"], claim["modified"],
                                              "Review required"), {"saved": True})
        self.assertIsNone(draft.custom_hr_full_dob)
        self.frappe.session.user = "hr@example.invalid"
        draft.custom_offline_aadhaar_verified = 1
        draft.save()
        with self.assertRaises(Refused):
            self.approval.approve_and_create_employee(draft.name, str(draft.modified))
        self.employee.insert.assert_not_called()
        draft.custom_hr_full_dob = "1990-06-07"
        draft.save()
        with self.assertRaises(Refused):
            self.approval.approve_and_create_employee(draft.name, str(draft.modified))
        self.employee.insert.assert_not_called()
        # Deliberately invalid token for the isolated adapter. Never used on ERPNext.
        draft.aadhaar_number = "UNIT-TEST-NOT-AN-ID"
        draft.save()
        result = self.approval.approve_and_create_employee(draft.name, str(draft.modified))
        repeated = self.approval.approve_and_create_employee(draft.name, str(draft.modified))
        self.assertEqual(result, {"employee": "MOCK-EMPLOYEE", "created": True})
        self.assertEqual(repeated, {"employee": "MOCK-EMPLOYEE", "created": False})
        self.employee.insert.assert_called_once()
        self.assertEqual(draft.verification_status, "Verified")
