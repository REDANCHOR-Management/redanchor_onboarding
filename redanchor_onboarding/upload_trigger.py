"""Queue only a separately approved, private scan-copy upload."""
import base64
import hashlib
import json
import re
from uuid import uuid4

SCAN_WORKER = "onboarding-scan-worker@redanchor.in"
SCAN_ROLE = "Onboarding Scan Worker"

import frappe

from .scan_copy_preview import PreparationError, prepare_preview
from .scan_results import agreed_suggestions

INTAKE = "Employee Intake Form"
SCAN_FIELD = "custom_scan_copy"
PREVIEW_FIELD = "custom_scan_preview"
STATE_FIELDS = ("custom_scan_file", "custom_scan_digest", "custom_scan_status",
                "custom_scan_suggestions", PREVIEW_FIELD)
FICTIONAL_SOURCE_DIGESTS = frozenset({
    "2004662df86f544c916e1510a29a0dd41dce877f1c19a5a707756c2d1b2e53b7",
    "7040c01e1b354c8a3368d1440c35c48383cccb20435fa470c336588fb2093ba6",
})
EMPTY_SCAN = dict.fromkeys(STATE_FIELDS)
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
    if (digest in FICTIONAL_SOURCE_DIGESTS
        and digest in frappe.conf.get("redanchor_scan_approved_digests", [])):
        return path, digest, payload
    return None


def protect_scan_metadata(doc, method=None):
    previous = doc.get_doc_before_save()
    if any(doc.get(key) != (previous.get(key) if previous else None) for key in STATE_FIELDS):
        frappe.throw("Scan metadata is maintained by the scan service.", frappe.PermissionError)
    if previous and doc.get(SCAN_FIELD) != previous.get(SCAN_FIELD):
        doc.update(EMPTY_SCAN)


def require_hr():
    if (not frappe.conf.get("redanchor_scan_enabled")
        or "HR Manager" not in frappe.get_roles()):
        frappe.throw("An HR Manager must review the scan preview.", frappe.PermissionError)


def editable_draft(docname):
    draft = frappe.get_doc(INTAKE, docname, for_update=True)
    draft.check_permission("write")
    if draft.docstatus != 0 or draft.created_employee:
        frappe.throw("Open an editable intake draft.")
    return draft


def validate_scan_copy_upload(file, method=None):
    if (not frappe.conf.get("redanchor_scan_enabled")
        or file.attached_to_doctype != INTAKE or file.attached_to_field != SCAN_FIELD):
        return
    require_hr()
    editable_draft(file.attached_to_name)
    if not prepared_file(file):
        frappe.throw("Only the approved fictional scan fixtures can be used.")


def selected_source(draft, file_name):
    try:
        file = frappe.get_doc("File", file_name, for_update=True)
        if file.attached_to_name == draft.name and file.file_url == draft.get(SCAN_FIELD):
            return prepared_file(file)
    except (frappe.DoesNotExistError, OSError):
        return None
    return None


def preview_bytes(draft, record):
    source = selected_source(draft, draft.custom_scan_file)
    if not source or source[1] != record["source_digest"]:
        return None
    try:
        payload = render_preview(source[2], record["boxes"])
    except PreparationError:
        return None
    return payload if hashlib.sha256(payload).hexdigest() == record["digest"] else None


def render_preview(source, boxes):
    return prepare_preview(source, **{key: tuple(value) if value is not None else None
                                     for key, value in boxes.items()})


def image_payload(payload, digest):
    return {"mime_type": "image/png", "sha256": digest,
            "data": base64.b64encode(payload).decode("ascii")}


@frappe.whitelist(methods=["POST"])
def prepare_scan_preview(docname, regions):
    require_hr()
    draft = editable_draft(docname)
    if draft.custom_scan_status == "Scanning":
        frappe.throw("Wait for the current scan to finish.")
    if not isinstance(regions, str) or len(regions) > 320:
        frappe.throw("Select the name and exclusion regions.")
    try:
        boxes = json.loads(regions)
        if (not isinstance(boxes, dict) or set(boxes) != {"name_box", "dob_box", "identifier_box", "code_box"}
            or not all(value is None or isinstance(value, list) for value in boxes.values())):
            raise PreparationError("Select the name and exclusion regions.")
    except (ValueError, TypeError):
        frappe.throw("Select the name and exclusion regions.")
    if not draft.get(SCAN_FIELD):
        frappe.throw("Save a private approved fictional scan source first.")
    file_name = frappe.db.get_value("File", {
        "attached_to_doctype": INTAKE, "attached_to_name": draft.name, "attached_to_field": SCAN_FIELD,
        "is_private": 1, "file_url": draft.get(SCAN_FIELD),
    }, "name")
    source = selected_source(draft, file_name) if file_name else None
    if not source:
        frappe.throw("Only the approved fictional scan fixtures can be used.")
    try:
        payload = render_preview(source[2], boxes)
    except PreparationError as exc:
        frappe.throw(str(exc))
    digest = hashlib.sha256(payload).hexdigest()
    record = {
        "revision": uuid4().hex, "digest": digest, "source_digest": source[1],
        "reviewer": frappe.session.user, "boxes": boxes,
    }
    draft.db_set({**EMPTY_SCAN, "custom_scan_file": file_name, "custom_scan_status": "Preview ready",
                  PREVIEW_FIELD: json.dumps(record)})
    return {**image_payload(payload, digest), "revision": record["revision"]}


@frappe.whitelist(methods=["POST"])
def approve_scan_preview(docname, revision, digest):
    require_hr()
    draft = editable_draft(docname)
    if draft.custom_scan_status != "Preview ready" or not draft.get(PREVIEW_FIELD):
        frappe.throw("Prepare a new scan preview.")
    record = json.loads(draft.get(PREVIEW_FIELD))
    if ((revision, digest, frappe.session.user) != (record["revision"], record["digest"], record["reviewer"])
        or preview_bytes(draft, record) is None):
        frappe.throw("The preview changed. Prepare and review it again.")
    draft.db_set({"custom_scan_digest": record["digest"], "custom_scan_status": "Queued"})
    return {"queued": True}


def approved_preview(draft):
    spec = draft.get(PREVIEW_FIELD)
    if not spec or not draft.custom_scan_file or not draft.custom_scan_digest:
        return None
    record = json.loads(spec)
    if record["digest"] != draft.custom_scan_digest:
        return None
    return preview_bytes(draft, record)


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
    if approved_preview(draft) is None:
        draft.db_set({**EMPTY_SCAN, "custom_scan_status": "Scan unavailable"})
        return None
    draft.db_set("custom_scan_status", "Scanning")
    return {"name": draft.name, "sha256": draft.custom_scan_digest, "modified": str(draft.modified)}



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
    payload = approved_preview(draft)
    if payload is None:
        frappe.throw("Scan service access denied.", frappe.PermissionError)
    return image_payload(payload, digest)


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
    if approved_preview(draft) is None:
        draft.db_set({**EMPTY_SCAN, "custom_scan_status": "Review required"})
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
