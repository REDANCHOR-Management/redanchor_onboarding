"""Invoke only during separately approved release, never import for local tests."""
import json
import hashlib
from pathlib import Path
import frappe
from .core import OWNER

BASELINE_SHA256 = "44b3696fe174ffeac5a07e68233fe76b600fb61ae4af061398fa171a05cd205b"


def execute():
    button = frappe.get_doc("Client Script", "Employee : Unlock Button")
    candidate = Path(__file__).with_name("Employee-Unlock-Button.candidate.js").read_text()
    current = button.script or ""
    if current != candidate and hashlib.sha256(current.encode()).hexdigest() != BASELINE_SHA256:
        frappe.throw("Existing Employee unlock button changed; reconcile before migration")
    if button.dt != "Employee" or not button.enabled or button.view != "Form":
        frappe.throw("Unexpected Employee unlock button configuration")
    if not frappe.db.exists("User", OWNER):
        frappe.throw("Confirmed owner User must exist before migration")
    if not frappe.db.exists("Role", "Owner Authorization"):
        frappe.get_doc({"doctype":"Role","role_name":"Owner Authorization","desk_access":1}).insert()
    for schema in json.loads(Path(__file__).with_name("schema.json").read_text()):
        if not frappe.db.exists("DocType", schema["name"]):
            frappe.get_doc(schema).insert()
    if not frappe.db.exists("Email Template", "REDANCHOR Owner Authorization"):
        frappe.get_doc({"doctype":"Email Template","name":"REDANCHOR Owner Authorization",
          "subject":"REDACTED | REDANCHOR® Authorization", "use_html":1,
          "response_html": """<h2>REDANCHOR® Authorization</h2>
<p>Request {{ request_id | e }} · Requested by {{ requester | e }}</p>
<p>{{ action | e }} · {{ target | e }}</p><p>{{ effect | e }}</p>
<p><strong>{{ otp | e }}</strong></p><p>Expires {{ expiry_ist | e }}</p>
<p>Share this code with the requesting employee only if you approve this exact action.</p>
<p>REDANCHOR® · Owner authorization</p>"""}).insert()
    frappe.get_doc("User", OWNER).add_roles("Owner Authorization")
    if current != candidate:
        button.script = candidate
        button.save()  # native Version retains the code-only source change
    # Activation, retention gate and single pilot Employee remain unset. Legacy button path remains.


def restore_button():
    """Operator-only rollback helper, not a whitelisted API. Retain audit/retention hooks."""
    if frappe.conf.get("owner_otp_enabled"):
        frappe.throw("Revoke pending requests and disable pilot before restoring the button")
    button = frappe.get_doc("Client Script", "Employee : Unlock Button")
    current = button.script or ""
    candidate = Path(__file__).with_name("Employee-Unlock-Button.candidate.js").read_text()
    baseline = Path(__file__).with_name("Employee-Unlock-Button.readback.js").read_text()
    if current == baseline:
        return
    if current != candidate:
        frappe.throw("Unlock button changed after pilot; reconcile before restore")
    button.script = baseline
    button.save()
