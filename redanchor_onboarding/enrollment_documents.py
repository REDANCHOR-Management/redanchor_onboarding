"""The single private upload area for Employee Intake Form."""
from hashlib import sha256
from pathlib import Path
from time import monotonic

import frappe
from frappe.utils import get_datetime

from .enrollment_access import enabled, pcr_available
from .enrollment_ocr import MAX_BYTES, MAX_FILES, ScanUnavailable, read_document, scan_batch

INTAKE = "Employee Intake Form"
UPLOAD_AREA = "custom_enrollment_documents"
AADHAAR_FILE = "custom_enrollment_aadhaar_file"
AADHAAR_DIGEST = "custom_enrollment_aadhaar_digest"
SCOPED_FIELDS = (UPLOAD_AREA, "aadhaar_card", "aadhaar_card_back", "bank_passbook__cancelled_cheque", "pan_card")
IMAGES = {".png", ".jpeg", ".jpg"}
DOCUMENTS = IMAGES | {".pdf"}


def require_hr(docname):
    if "HR Manager" not in frappe.get_roles():
        frappe.throw("Only an HR Manager can scan intake documents.", frappe.PermissionError)
    if not enabled(docname):
        frappe.throw("Document scanning is currently unavailable.")


def editable_draft(docname, *, lock=False):
    doc = frappe.get_doc(INTAKE, docname, for_update=lock)
    doc.check_permission("write")
    if doc.docstatus != 0 or doc.get("created_employee"):
        frappe.throw("Open an editable intake draft.")
    return doc


def require_current(doc, reviewed_modified):
    if not reviewed_modified or get_datetime(reviewed_modified) != doc.modified:
        frappe.throw("This intake changed. Reload and review the saved form.")


def authorized_files(docname):
    # Parent write access was checked by the caller. No attachment URLs are accepted as input.
    return frappe.get_all("File", filters={
        "attached_to_doctype": INTAKE, "attached_to_name": docname,
        "attached_to_field": ("in", SCOPED_FIELDS), "is_private": 1,
    }, fields=["name", "file_name", "file_size", "attached_to_field", "modified"],
       order_by="creation asc, name asc", page_length=MAX_FILES + 1)


def private_bytes(file_id, docname, allowed_fields=SCOPED_FIELDS, *, lock=False):
    entry = frappe.get_doc("File", file_id, for_update=lock)
    entry.check_permission("read")
    if (entry.attached_to_doctype != INTAKE or entry.attached_to_name != docname or
        entry.attached_to_field not in allowed_fields or not entry.is_private or
        not (entry.file_url or "").startswith("/private/files/") or
        not isinstance(entry.file_size, int) or not 0 < entry.file_size <= MAX_BYTES):
        raise ScanUnavailable()
    extension = Path(entry.file_name or "").suffix.lower()
    if extension not in DOCUMENTS:
        raise ScanUnavailable()
    data = entry.get_content()
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_BYTES:
        raise ScanUnavailable()
    png, jpeg, pdf = data.startswith(b"\x89PNG\r\n\x1a\n"), data.startswith(b"\xff\xd8\xff"), data.startswith(b"%PDF-")
    if not (png and extension == ".png" or jpeg and extension in {".jpeg", ".jpg"} or pdf and extension == ".pdf"):
        raise ScanUnavailable()
    return entry, data


def validate_unified_upload(file, method=None):
    if file.attached_to_doctype != INTAKE or file.attached_to_field != UPLOAD_AREA:
        return
    require_hr(file.attached_to_name)
    draft = editable_draft(file.attached_to_name, lock=True)
    if len(authorized_files(draft.name)) > MAX_FILES:
        frappe.throw("Keep up to six documents on this intake.")
    try:
        private_bytes(file.name, draft.name, (UPLOAD_AREA,))
    except (ScanUnavailable, OSError):
        frappe.throw("Upload a private JPG, PNG or PDF up to 8 MB.")


def protect_document_review(doc, method=None):
    previous = doc.get_doc_before_save()
    if any(((previous.get(key) if previous else None) or None) != (doc.get(key) or None)
           for key in (AADHAAR_FILE, AADHAAR_DIGEST, "custom_enrollment_review_ticket")):
        frappe.throw("Use the document action to select the Aadhaar photo.", frappe.PermissionError)


def document_set(docname, *, lock=False):
    """Bind the private files to their field, record, bytes and the reviewed batch."""
    rows = authorized_files(docname)
    if not 0 < len(rows) <= MAX_FILES:
        frappe.throw("Attach one to six private documents before scanning.")
    parts, photos, originals = [], set(), {}
    for row in rows:
        try:
            entry, data = private_bytes(row.name, docname, lock=lock)
        except (ScanUnavailable, OSError, frappe.DoesNotExistError):
            frappe.throw("Replace the unreadable attachment with a private JPG, PNG or PDF.")
        parts.append((entry.name, entry.attached_to_field, str(entry.modified), sha256(data).hexdigest()))
        if Path(entry.file_name).suffix.lower() in IMAGES:
            photos.add(entry.name)
        if not lock:
            originals[entry.name] = data
    return sha256(repr((docname, sorted(parts))).encode()).hexdigest(), photos, originals


def bind_review(doc, selected, digest):
    # Advance the native version as well, so another tab cannot approve an older selection.
    doc.db_set({AADHAAR_FILE: selected, AADHAAR_DIGEST: digest if selected else None,
                "custom_offline_aadhaar_verified": 0, "custom_enrollment_review_ticket": None})


def review_state(doc):
    return {key: doc.get(key) for key in (AADHAAR_FILE, AADHAAR_DIGEST, "modified", "modified_by",
                                         "custom_offline_aadhaar_verified", "custom_enrollment_review_ticket")}


def ensure_aadhaar_copy(intake):
    if not intake.get(AADHAAR_FILE):
        frappe.throw("Choose the Aadhaar photo before creating the Employee.")
    digest, photos, _ = document_set(intake.name, lock=True)
    if intake.get(AADHAAR_FILE) not in photos or digest != intake.get(AADHAAR_DIGEST):
        frappe.throw("The documents changed. Scan or choose the Aadhaar photo again, then review the details.")


@frappe.whitelist()
def enrollment_options(docname):
    if "HR Manager" not in frappe.get_roles() or not enabled(docname):
        return {"enabled": False}
    doc = editable_draft(docname)
    rows = authorized_files(doc.name)
    return {"enabled": True, "pcr_available": pcr_available(),
            "documents": [{"id": row.name, "name": row.file_name,
            "photo": Path(row.file_name or "").suffix.lower() in IMAGES}
            for row in rows[:MAX_FILES]], "aadhaar_selected": bool(doc.get(AADHAAR_FILE))}


@frappe.whitelist(methods=["POST"])
def scan_documents(docname, reviewed_modified):
    require_hr(docname)
    before = editable_draft(docname)
    require_current(before, reviewed_modified)
    digest, photos, originals = document_set(before.name)
    tessdata = frappe.conf.get("redanchor_enrollment_tessdata")
    deadline = monotonic() + 20
    result = scan_batch(list(originals.items()), lambda data: read_document(data, tessdata, deadline))
    after = editable_draft(docname, lock=True)
    require_current(after, reviewed_modified)
    current, _, _ = document_set(after.name, lock=True)
    if current != digest:
        frappe.throw("The documents changed. Scan the current attachments again.")
    selected = next((item["id"] for item in result["documents"]
                     if item["type"] == "aadhaar" and item["id"] in photos), None)
    bind_review(after, selected, digest)
    result["aadhaar_selected"] = bool(selected)
    from .enrollment_review import stage_review
    result["review_ticket"] = stage_review(after, result["suggestions"])
    result["review_state"] = review_state(after)
    return result


@frappe.whitelist(methods=["POST"])
def confirm_aadhaar_photo(docname, file_id, reviewed_modified):
    """HR fallback when the private photo could not be classified automatically."""
    require_hr(docname)
    draft = editable_draft(docname, lock=True)
    require_current(draft, reviewed_modified)
    digest, photos, _ = document_set(draft.name, lock=True)
    if file_id not in photos:
        frappe.throw("Choose the private Aadhaar photo from this intake.")
    bind_review(draft, file_id, digest)
    return {"aadhaar_selected": True, "review_state": review_state(draft)}


@frappe.whitelist(methods=["POST"])
def create_enrollment_employee(docname, reviewed_modified, bank_mode):
    require_hr(docname)
    if bank_mode not in {"now", "later"}:
        frappe.throw("Choose when to verify the bank details.")
    from .approval import _approve_employee
    return _approve_employee(docname, reviewed_modified, bank_mode=bank_mode)
