"""The single private upload area for Employee Intake Form."""
from hashlib import sha256
from pathlib import Path

import frappe
from frappe.utils import get_datetime

from .enrollment_ocr import MAX_BYTES, MAX_FILES, ScanUnavailable, read_document, scan_batch

INTAKE = "Employee Intake Form"
UPLOAD_AREA = "custom_enrollment_documents"
AADHAAR_FILE = "custom_enrollment_aadhaar_file"
AADHAAR_DIGEST = "custom_enrollment_aadhaar_digest"
SCOPED_FIELDS = (UPLOAD_AREA, "aadhaar_card", "aadhaar_card_back", "bank_passbook__cancelled_cheque")
IMAGES = {".png", ".jpeg", ".jpg"}
DOCUMENTS = IMAGES | {".pdf"}


def enabled():
    return frappe.conf.get("redanchor_unified_intake_enabled") is True


def require_hr():
    frappe.only_for("HR Manager")
    if not enabled():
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
       order_by="creation asc", page_length=MAX_FILES + 1)


def private_bytes(file_id, docname, allowed_fields=SCOPED_FIELDS):
    entry = frappe.get_doc("File", file_id)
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
    require_hr()
    draft = editable_draft(file.attached_to_name, lock=True)
    if len(authorized_files(draft.name)) > MAX_FILES:
        frappe.throw("Keep up to six documents on this intake.")
    try:
        private_bytes(file.name, draft.name, (UPLOAD_AREA,))
    except (ScanUnavailable, OSError):
        frappe.throw("Upload a private JPG, PNG or PDF up to 8 MB.")


def protect_document_review(doc, method=None):
    previous = doc.get_doc_before_save()
    if any((previous.get(key) if previous else None) != doc.get(key) for key in (AADHAAR_FILE, AADHAAR_DIGEST, "custom_enrollment_review_ticket")):
        frappe.throw("Use the document action to select the Aadhaar photo.", frappe.PermissionError)


def set_aadhaar_file(doc, file_id, data):
    doc.db_set({AADHAAR_FILE: file_id, AADHAAR_DIGEST: sha256(data).hexdigest()}, update_modified=False)


def ensure_aadhaar_copy(intake):
    try:
        if intake.get(AADHAAR_FILE):
            entry, data = private_bytes(intake.get(AADHAAR_FILE), intake.name)
            if Path(entry.file_name).suffix.lower() in IMAGES and sha256(data).hexdigest() == intake.get(AADHAAR_DIGEST):
                return
        # The previously supported manual front-photo field is also valid when saved privately.
        for row in authorized_files(intake.name):
            if row.attached_to_field != "aadhaar_card" or not intake.get("aadhaar_card"):
                continue
            entry, _ = private_bytes(row.name, intake.name, ("aadhaar_card",))
            if entry.file_url == intake.get("aadhaar_card") and Path(entry.file_name).suffix.lower() in IMAGES:
                return
    except (ScanUnavailable, OSError, frappe.DoesNotExistError):
        pass
    frappe.throw("Upload and identify the Aadhaar photo before creating the Employee.")


@frappe.whitelist()
def enrollment_options(docname):
    if not enabled() or "HR Manager" not in frappe.get_roles():
        return {"enabled": False}
    doc = editable_draft(docname)
    rows = authorized_files(doc.name)
    return {"enabled": True, "documents": [{"id": row.name, "name": row.file_name,
            "photo": Path(row.file_name or "").suffix.lower() in IMAGES}
            for row in rows[:MAX_FILES]], "aadhaar_selected": bool(doc.get(AADHAAR_FILE) or doc.get("aadhaar_card"))}


@frappe.whitelist(methods=["POST"])
def scan_documents(docname, reviewed_modified):
    require_hr()
    before = editable_draft(docname)
    require_current(before, reviewed_modified)
    rows = authorized_files(before.name)
    if not 0 < len(rows) <= MAX_FILES:
        frappe.throw("Attach one to six private documents before scanning.")
    originals = {}
    for row in rows:
        try:
            originals[row.name] = private_bytes(row.name, before.name)[1]
        except (ScanUnavailable, OSError):
            continue
    if not originals:
        frappe.throw("The documents could not be read. Upload a clearer file or enter the details manually.")
    tessdata = frappe.conf.get("redanchor_enrollment_tessdata")
    result = scan_batch(list(originals.items()), lambda data: read_document(data, tessdata))
    after = editable_draft(docname, lock=True)
    require_current(after, reviewed_modified)
    current_rows = authorized_files(after.name)
    if [(x.name, x.modified) for x in current_rows] != [(x.name, x.modified) for x in rows]:
        frappe.throw("The documents changed. Scan the current attachments again.")
    for item in result["documents"]:
        if item["type"] != "aadhaar":
            continue
        source = next(row for row in rows if row.name == item["id"])
        if Path(source.file_name).suffix.lower() in IMAGES:
            try:
                _, current = private_bytes(source.name, after.name)
            except (ScanUnavailable, OSError):
                frappe.throw("The Aadhaar photo changed. Scan the current attachments again.")
            if current != originals[source.name]:
                frappe.throw("The Aadhaar photo changed. Scan the current attachments again.")
            set_aadhaar_file(after, source.name, current)
            break
    result["aadhaar_selected"] = bool(after.get(AADHAAR_FILE) or after.get("aadhaar_card"))
    from .enrollment_review import stage_review
    result["review_ticket"] = stage_review(after, result["suggestions"])
    return result


@frappe.whitelist(methods=["POST"])
def confirm_aadhaar_photo(docname, file_id, reviewed_modified):
    """HR fallback when the private photo could not be classified automatically."""
    require_hr()
    draft = editable_draft(docname, lock=True)
    require_current(draft, reviewed_modified)
    try:
        entry, data = private_bytes(file_id, draft.name)
        if Path(entry.file_name).suffix.lower() not in IMAGES:
            raise ScanUnavailable()
    except (ScanUnavailable, OSError, frappe.DoesNotExistError):
        frappe.throw("Choose the private Aadhaar photo from this intake.")
    set_aadhaar_file(draft, file_id, data)
    return {"aadhaar_selected": True}


@frappe.whitelist(methods=["POST"])
def create_enrollment_employee(docname, reviewed_modified, bank_mode):
    require_hr()
    if bank_mode not in {"now", "later"}:
        frappe.throw("Choose when to verify the bank details.")
    from .approval import _approve_employee
    return _approve_employee(docname, reviewed_modified, bank_mode=bank_mode)
