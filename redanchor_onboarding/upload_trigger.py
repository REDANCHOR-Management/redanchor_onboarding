"""Queue only a separately approved, private scan-copy upload."""
import base64
import hashlib
import json
import re

SCAN_WORKER = "onboarding-scan-worker@redanchor.in"
SCAN_ROLE = "Onboarding Scan Worker"

import frappe

from .scan_results import agreed_suggestions

INTAKE = "Employee Intake Form"
SCAN_FIELD = "custom_scan_copy"
STATE_FIELDS = ("custom_scan_file", "custom_scan_digest", "custom_scan_status", "custom_scan_suggestions")
OUTCOMES = {"Review required", "Suggestions ready", "Scan unavailable"}


def prepared_file(file):
    if (file.attached_to_doctype != INTAKE or file.attached_to_field != SCAN_FIELD
        or not file.is_private or not file.attached_to_name):
        return None
    path = file.file_url or ""
    if not re.fullmatch(r"/private/files/[A-Za-z0-9_.%-]+[.]png", path):
        return None
    limit = 2 * 1024 * 1024
    if not isinstance(file.file_size, int) or not 0 < file.file_size <= limit:
        return None
    payload = file.get_content()
    if not isinstance(payload, bytes) or not 0 < len(payload) <= limit or not payload.startswith(bytes.fromhex("89504e470d0a1a0a")):
        return None
    digest = hashlib.sha256(payload).hexdigest()
    if digest in frappe.conf.get("redanchor_scan_approved_digests", []):
        return path, digest, payload
    return None


def protect_scan_metadata(doc, method=None):
    previous = doc.get_doc_before_save()
    if any(doc.get(key) != (previous.get(key) if previous else None) for key in STATE_FIELDS):
        frappe.throw("Scan metadata is maintained by the scan service.", frappe.PermissionError)


def queue_scan_copy(file, method=None):
    if not frappe.conf.get("redanchor_scan_enabled") or file.attached_to_doctype != INTAKE or file.attached_to_field != SCAN_FIELD:
        return
    if "HR Manager" not in frappe.get_roles():
        frappe.throw("An HR Manager must upload a scan copy.", frappe.PermissionError)
    draft = frappe.get_doc(INTAKE, file.attached_to_name, for_update=True)
    draft.check_permission("write")
    if draft.docstatus != 0 or draft.created_employee:
        frappe.throw("Upload a scan copy to an editable intake draft.")
    approved = prepared_file(file)
    if not approved:
        frappe.throw("This file is outside the approved scan-copy allowlist.")
    if draft.custom_scan_digest == approved[1]:
        return
    if draft.custom_scan_status in ("Queued", "Scanning"):
        frappe.throw("Wait for the current scan to finish.")
    draft.db_set({"custom_scan_file": file.name, "custom_scan_digest": approved[1], "custom_scan_status": "Queued", "custom_scan_suggestions": None})


def require_worker():
    account = frappe.conf.get("redanchor_scan_worker")
    if (not frappe.conf.get("redanchor_scan_enabled") or account != SCAN_WORKER
        or frappe.session.user != SCAN_WORKER or SCAN_ROLE not in frappe.get_roles()):
        frappe.throw("Scan service access denied.", frappe.PermissionError)


@frappe.whitelist(methods=["POST"])
def claim_scan():
    require_worker()
    records = frappe.get_all(INTAKE, filters={"docstatus": 0, "custom_scan_status": "Queued"},
                              fields=["name"], order_by="modified asc", page_length=1)
    if not records:
        return None
    draft = frappe.get_doc(INTAKE, records[0].name, for_update=True)
    if draft.docstatus != 0 or draft.created_employee or draft.custom_scan_status != "Queued":
        return None
    file = frappe.get_doc("File", draft.custom_scan_file)
    approved = prepared_file(file)
    if file.attached_to_name != draft.name or not approved or approved[1] != draft.custom_scan_digest:
        draft.db_set("custom_scan_status", "Scan unavailable")
        return None
    draft.db_set("custom_scan_status", "Scanning")
    return {"name": draft.name, "sha256": approved[1], "modified": str(draft.modified)}



@frappe.whitelist(methods=["GET"])
def read_approved_scan(docname, digest, reviewed_modified):
    require_worker()
    if (not isinstance(docname, str) or not 1 <= len(docname) <= 140
        or not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest)):
        frappe.throw("Scan service access denied.", frappe.PermissionError)
    draft = frappe.get_doc(INTAKE, docname, for_update=True)
    if (draft.docstatus != 0 or draft.created_employee or draft.custom_scan_status != "Scanning"
        or draft.custom_scan_digest != digest or str(draft.modified) != reviewed_modified):
        frappe.throw("Scan service access denied.", frappe.PermissionError)
    file = frappe.get_doc("File", draft.custom_scan_file)
    approved = prepared_file(file)
    if file.attached_to_name != draft.name or not approved or approved[1] != digest:
        frappe.throw("Scan service access denied.", frappe.PermissionError)
    # JSON keeps approved bytes out of n8n's persistent binary-data manager.
    return {
        "mime_type": "image/png",
        "sha256": approved[1],
        "data": base64.b64encode(approved[2]).decode("ascii"),
    }

@frappe.whitelist(methods=["POST"])
def finish_scan(docname, digest, reviewed_modified, status, readings=None):
    require_worker()
    if status not in OUTCOMES:
        frappe.throw("Invalid scan status.")
    draft = frappe.get_doc(INTAKE, docname, for_update=True)
    if draft.docstatus != 0 or draft.created_employee or draft.custom_scan_status != "Scanning":
        return {"saved": False}
    if draft.custom_scan_digest != digest:
        return {"saved": False}
    if str(draft.modified) != reviewed_modified:
        draft.db_set({"custom_scan_status": "Review required", "custom_scan_suggestions": None})
        return {"saved": False}
    suggestions = agreed_suggestions(readings) if status != "Scan unavailable" else {}
    if status != "Scan unavailable":
        status = "Suggestions ready" if suggestions else "Review required"
    draft.db_set({"custom_scan_status": status, "custom_scan_suggestions":
                  json.dumps(suggestions, ensure_ascii=False) if suggestions else None})
    return {"saved": True}
