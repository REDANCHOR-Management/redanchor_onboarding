import base64
import hashlib
import importlib
import json
import sys
import types
import unittest

from preview_binding_fixture import CHOICES, worksheet


class Refused(Exception):
    pass


class Record(dict):
    __getattr__ = dict.get

    def check_permission(self, permission):
        if self.get("deny_write"):
            raise PermissionError(permission)

    def db_set(self, values, value=None):
        if isinstance(values, str):
            values = {values: value}
        self.update(values, modified=str(int(self.modified) + 1))

    def get_doc_before_save(self):
        return self.previous

    def get_content(self):
        return self.payload


def sha(value):
    return hashlib.sha256(value).hexdigest()


class BindingTests(unittest.TestCase):
    def setUp(self):
        self.source = worksheet()
        self.other = worksheet(marker="ANOTHER-FICTIONAL-STRING")
        self.draft = Record(name="SYNTH-01", docstatus=0, modified="1",
                            custom_scan_copy="/private/files/fictional.png")
        self.file = Record(name="SYNTH-FILE", attached_to_name=self.draft.name,
                           attached_to_doctype="Employee Intake Form", attached_to_field="custom_scan_copy",
                           is_private=1, file_size=len(self.source), file_url=self.draft.custom_scan_copy,
                           payload=self.source)
        self.actor = ["HR Manager"]
        frappe = types.ModuleType("frappe")
        frappe.session = types.SimpleNamespace(user="hr-fictional")
        frappe.conf = {"redanchor_scan_enabled": True, "redanchor_scan_approved_digests": [sha(self.source), sha(self.other)],
                       "redanchor_scan_worker": "onboarding-scan-worker@redanchor.in"}
        frappe.whitelist = lambda **kwargs: lambda fn: fn
        frappe.get_roles = lambda: self.actor
        frappe.PermissionError = PermissionError
        frappe.DoesNotExistError = LookupError
        frappe.throw = self.throw
        frappe.get_doc = self.load
        frappe.db = types.SimpleNamespace(get_value=lambda *a: self.file.name)
        frappe.get_all = lambda *a, **k: [self.draft] if self.draft.custom_scan_status == "Queued" else []
        self.frappe = frappe
        self.addCleanup(self.restore_module, "frappe", sys.modules.get("frappe"))
        sys.modules["frappe"] = frappe
        self.api = importlib.import_module("redanchor_onboarding.upload_trigger")
        importlib.reload(self.api)
        self.api.FICTIONAL_SOURCE_DIGESTS = frozenset({sha(self.source), sha(self.other)})

    @staticmethod
    def restore_module(name, original):
        if original is None:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = original

    @staticmethod
    def throw(message, kind=Refused):
        raise kind(message)

    def load(self, doctype, name, for_update=False):
        self.assertTrue(for_update)
        record = self.file if doctype == "File" else self.draft
        self.assertEqual(name, record.name)
        return record

    def prepare(self, **changes):
        return self.api.prepare_scan_preview(self.draft.name, json.dumps(CHOICES | changes))

    def approve(self, preview):
        return self.api.approve_scan_preview(self.draft.name, preview["revision"], preview["sha256"])

    def become_worker(self):
        self.actor[:] = ["Onboarding Scan Worker"]
        self.frappe.session.user = self.api.SCAN_WORKER

    def test_upload_only_validates_then_approval_releases_the_exact_preview(self):
        self.api.validate_scan_copy_upload(self.file)
        self.assertIsNone(self.draft.custom_scan_status)
        review = self.prepare()
        self.assertIsNone(self.draft.custom_scan_digest)
        self.assertEqual(self.approve(review), {"queued": True})
        self.become_worker()
        claim = self.api.claim_scan()
        self.assertEqual(claim["sha256"], review["sha256"])
        payload = self.api.read_approved_scan(claim["name"], claim["sha256"], claim["modified"])
        self.assertEqual(payload["data"], review["data"])
        self.assertEqual(sha(base64.b64decode(payload["data"])), review["sha256"])
        self.assertNotEqual(base64.b64decode(payload["data"]), self.source)
        self.assertIsNone(self.draft.created_employee)

    def test_crop_change_revokes_old_approval_and_replay(self):
        previous = self.prepare()
        self.approve(previous)
        new = self.prepare(name_box=(8, 8, 190, 28))
        self.assertEqual(self.draft.custom_scan_status, "Preview ready")
        self.assertIsNone(self.draft.custom_scan_digest)
        for revision, digest in ((previous["revision"], previous["sha256"]),
                                 (new["revision"], previous["sha256"])):
            with self.assertRaises(Refused):
                self.api.approve_scan_preview(self.draft.name, revision, digest)
        same_bytes = self.prepare(name_box=(8, 8, 190, 28))
        self.assertEqual(new["sha256"], same_bytes["sha256"])
        with self.assertRaises(Refused):
            self.approve(new)
        self.assertEqual(self.approve(same_bytes), {"queued": True})

    def test_mutated_source_bytes_refuse_approval_even_if_no_visible_change(self):
        review = self.prepare()
        self.file.update(payload=self.other, file_size=len(self.other))
        with self.assertRaises(Refused):
            self.approve(review)
        self.assertIsNone(self.draft.custom_scan_digest)

    def test_mutated_source_bytes_after_claim_cannot_be_read_or_saved(self):
        self.approve(self.prepare())
        self.become_worker()
        claim = self.api.claim_scan()
        self.file.update(payload=self.other, file_size=len(self.other))
        with self.assertRaises(PermissionError):
            self.api.read_approved_scan(claim["name"], claim["sha256"], claim["modified"])
        result = self.api.finish_scan(claim["name"], claim["sha256"], claim["modified"], "Review required")
        self.assertEqual(result, {"saved": False})
        self.assertIsNone(self.draft.custom_scan_suggestions)
        self.assertIsNone(self.draft.custom_scan_digest)
        self.assertIsNone(self.draft.custom_scan_preview)

    def test_another_hr_session_or_worker_cannot_approve(self):
        review = self.prepare()
        self.frappe.session.user = "other-hr-fictional"
        with self.assertRaises(Refused):
            self.approve(review)
        self.become_worker()
        with self.assertRaises(PermissionError):
            self.approve(review)

    def test_file_outside_fixture_pin_is_refused_even_if_site_digest_is_listed(self):
        self.api.FICTIONAL_SOURCE_DIGESTS = frozenset({sha(self.other)})
        self.assertIn(sha(self.source), self.frappe.conf["redanchor_scan_approved_digests"])
        with self.assertRaises(Refused):
            self.api.validate_scan_copy_upload(self.file)
        with self.assertRaises(Refused):
            self.prepare()

    def test_attachment_change_invalidates_preview_and_existing_approval(self):
        self.approve(self.prepare())
        self.draft["previous"] = Record(self.draft)
        self.draft["custom_scan_copy"] = None
        self.api.protect_scan_metadata(self.draft)
        self.assertTrue(all(self.draft.get(key) is None for key in self.api.STATE_FIELDS))

    def test_legacy_queued_item_without_explicit_preview_is_refused(self):
        self.draft.update(custom_scan_status="Queued", custom_scan_digest=sha(self.source),
                          custom_scan_file=self.file.name)
        self.become_worker()
        self.assertIsNone(self.api.claim_scan())
        self.assertEqual(self.draft.custom_scan_status, "Scan unavailable")


if __name__ == "__main__":
    unittest.main()
