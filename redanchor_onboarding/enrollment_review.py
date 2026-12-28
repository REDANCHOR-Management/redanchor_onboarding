"""Transfer a reduced field sheet to the private n8n reader after explicit release."""
from base64 import b64encode
from io import BytesIO
import json
import re
from uuid import uuid4

import frappe
from PIL import Image, ImageDraw

from .enrollment_ocr import normalize_field
from .upload_trigger import require_worker

INTAKE = "Employee Intake Form"
TICKET = "custom_enrollment_review_ticket"
FIELDS = ("first_name", "middle_name", "last_name", "full_name", "date_of_birth", "gender")
LABELS = ("First name", "Middle name", "Last name", "Name as printed", "Full birth date", "Gender")
TTL_SECONDS = 180
RELEASE_REQUIREMENTS = (
    "provider_project_retention", "n8n_logs_and_pruning", "private_pull_route", "minimized_payload_approved",
)


def enabled():
    evidence = frappe.conf.get("redanchor_enrollment_external_release") or {}
    return (frappe.conf.get("redanchor_unified_intake_enabled") is True and
            isinstance(evidence, dict) and all(evidence.get(key) is True for key in RELEASE_REQUIREMENTS))


def reduced_field_sheet(suggestions):
    """Use a new canvas. Source pixels, address and identifiers are never inputs."""
    fields = {key: normalize_field(key, suggestions.get(key)) for key in FIELDS}
    if not any(fields.values()):
        return None
    rows = [f"{label}: {fields[key]}" for key, label in zip(FIELDS, LABELS) if fields[key]]
    image = Image.new("RGB", (900, 28 + 32 * len(rows)), "white")
    draw = ImageDraw.Draw(image)
    for index, line in enumerate(rows):
        draw.text((14, 10 + 32 * index), line, fill="black", font_size=23)
    with BytesIO() as stream:
        image.save(stream, format="PNG")
        return {"image": b64encode(stream.getvalue()).decode("ascii"), "fields": fields}


def cache_key(ticket):
    return "redanchor:enrollment:review:" + ticket


def stage_review(doc, suggestions):
    if not enabled():
        return None
    sheet = reduced_field_sheet(suggestions)
    if not sheet:
        return None
    ticket = uuid4().hex
    frappe.cache.set_value(cache_key(ticket), {
        "docname": doc.name, "modified": str(doc.modified), "phase": "Queued", **sheet,
    }, expires_in_sec=TTL_SECONDS)
    doc.db_set(TICKET, ticket, update_modified=False)
    return ticket


def ticket_is_valid(ticket):
    return isinstance(ticket, str) and re.fullmatch(r"[a-f0-9]{32}", ticket) is not None


@frappe.whitelist(methods=["POST"])
def claim_field_sheet():
    require_worker()
    if not enabled():
        return None
    rows = frappe.get_all(INTAKE, filters={"docstatus": 0, TICKET: ("is", "set")},
                          fields=["name"], order_by="modified asc", page_length=1)
    if not rows:
        return None
    doc = frappe.get_doc(INTAKE, rows[0].name, for_update=True)
    ticket = doc.get(TICKET)
    if not ticket_is_valid(ticket):
        return None
    job = frappe.cache.get_value(cache_key(ticket))
    doc.db_set(TICKET, None, update_modified=False)
    if (not job or job["phase"] != "Queued" or doc.created_employee or
        job["docname"] != doc.name or job["modified"] != str(doc.modified)):
        return None
    # Consume original cache image on claim. Only the reduced expected fields remain.
    image = job.pop("image")
    job["phase"] = "Claimed"
    frappe.cache.set_value(cache_key(ticket), job, expires_in_sec=TTL_SECONDS)
    return {"ticket": ticket, "image": image}


def corroborated_fields(expected, candidate):
    if not isinstance(candidate, dict) or set(candidate) != set(FIELDS):
        return {}
    kept = {}
    for name in FIELDS:
        evidence = expected.get(name)
        value = normalize_field(name, candidate[name])
        if evidence and value and evidence.casefold() == value.casefold():
            kept[name] = evidence
    return kept


@frappe.whitelist(methods=["POST"])
def finish_field_sheet(ticket, result=None):
    require_worker()
    if not enabled() or not ticket_is_valid(ticket):
        return {"saved": False}
    job = frappe.cache.get_value(cache_key(ticket))
    if not job or job["phase"] != "Claimed":
        return {"saved": False}
    doc = frappe.get_doc(INTAKE, job["docname"], for_update=True)
    current_job = frappe.cache.get_value(cache_key(ticket))
    if (not current_job or current_job["phase"] != "Claimed" or doc.created_employee or
        doc.docstatus != 0 or str(doc.modified) != job["modified"] or doc.get(TICKET)):
        return {"saved": False}
    if isinstance(result, str) and len(result) <= 1500:
        try:
            result = json.loads(result)
        except ValueError:
            result = None
    frappe.cache.set_value(cache_key(ticket), {
        "docname": doc.name, "modified": job["modified"],
        "phase": "Done" if isinstance(result, dict) and set(result) == set(FIELDS) else "Unavailable",
        "result": corroborated_fields(job["fields"], result),
    }, expires_in_sec=TTL_SECONDS)
    return {"saved": True}


@frappe.whitelist()
def read_field_sheet_result(docname, ticket):
    from .enrollment_documents import editable_draft, require_hr
    require_hr(docname)
    doc = editable_draft(docname)
    job = frappe.cache.get_value(cache_key(ticket)) if ticket_is_valid(ticket) else None
    if not job or job["docname"] != doc.name or job["modified"] != str(doc.modified):
        return {"phase": "Unavailable"}
    phase = job["phase"]
    return {"phase": phase, "suggestions": job.get("result", {}) if phase == "Done" else {}}
