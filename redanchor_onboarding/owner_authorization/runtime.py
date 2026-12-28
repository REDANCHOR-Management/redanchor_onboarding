"""Frappe 16 adapter. Inert until separately approved migration/configuration.
Never expose a generic execute method or return a Document/EmailQueue to the client.
"""
import json
import hmac
from contextlib import contextmanager
from datetime import datetime, timezone
from dataclasses import asdict
from email.utils import formataddr
import frappe
from frappe.email.doctype.email_queue.email_queue import EmailQueue
from frappe.rate_limiter import rate_limit
from .core import Service, Request, OWNER, ACTION, EFFECT, fingerprint
from .mail import redact_mime

REGISTER = "OTP Authorization Register"
EVENT = "OTP Authorization Event"
_CONTEXT = object()


def enabled():
    # Two explicit release gates. Mail transport audit must prove all ERP retained copies can be scrubbed.
    if not frappe.conf.get("owner_otp_enabled") or not frappe.conf.get("owner_otp_mail_retention_verified"):
        frappe.throw("Owner authorization pilot is not activated")
    if frappe.session.user == "Guest":
        frappe.throw("Sign in required", frappe.PermissionError)


def stamp():
    return datetime.now(timezone.utc).timestamp()


class Store:
    def __init__(self):
        from frappe.utils.password import get_encryption_key
        # Existing site secret; no new API key. Domain separation is implemented in core.
        self.key = get_encryption_key().encode()
        self.locked = False
        # Approved action registry. New actions add one handler/snapshot definition here.
        self.actions = {ACTION: {"doctype": "Employee", "effect": EFFECT, "version": 1,
            "handler": self.pcr_unlock, "snapshot": self.pcr_snapshot,
            "label": "Unlock Bank Details"}}

    @contextmanager
    def atomic(self, user, target, target_doctype):
        # Fixed order, no cached reads. Parent Employee lock serializes duplicate requests and execution.
        frappe.db.get_value("User", user, "name", for_update=True)
        frappe.db.get_value(target_doctype, target, "name", for_update=True)
        self.locked = True
        try:
            yield  # POST commits on successful response. Never send mail here.
        finally:
            self.locked = False

    @contextmanager
    def action_savepoint(self):
        point = "owner_otp_action"
        frappe.db.savepoint(point)
        try:
            yield
        except Exception:
            frappe.db.rollback(save_point=point)
            raise

    def snapshot(self, user, target, action=ACTION):
        return self.actions[action]["snapshot"](user, target)

    def pcr_snapshot(self, user, target):
        if user == "Guest":
            raise PermissionError("Sign in required")
        if target != frappe.conf.get("owner_otp_pilot_employee"):
            raise PermissionError("Employee is outside the approved pilot")
        doc = frappe.get_doc("Employee", target)
        if not doc.has_permission("read", user=user) or not doc.has_permission("write", user=user):
            raise PermissionError("Employee permission required")
        if not doc.get("custom_bank_lock"):
            raise PermissionError("Bank details are already unlocked")
        # No account/IFSC values in register/audit. Only a keyed fingerprint leaves memory.
        return {"target": target, "modified": str(doc.modified), "docstatus": doc.docstatus,
            "bank_ac_no": doc.get("bank_ac_no"), "ifsc_code": doc.get("ifsc_code"),
            "seal": doc.get("custom_pcr_bank_seal_state"), "lock": doc.get("custom_bank_lock"),
            "verified": doc.get("custom_bank_verified"), "clearance": doc.get("custom_payment_clearance")}

    def get(self, request_id):
        row = frappe.db.get_value(REGISTER, request_id, "payload", for_update=self.locked)
        if not row:
            raise PermissionError("Request unavailable")
        return Request(**json.loads(row))

    def put(self, r):
        values = {"requester": r.requester, "target_doctype": r.target_doctype, "target_reference": r.target,
            "action": r.action, "effect": r.effect, "state": r.state,
            "expires_epoch": r.expires, "payload": json.dumps(asdict(r)), "fixed_recipient": OWNER}
        if frappe.db.exists(REGISTER, r.name):
            # Service-only rows; bypass is scoped to authorization metadata, never Employee.
            frappe.db.set_value(REGISTER, r.name, values, update_modified=False)
        else:
            doc = frappe.get_doc(dict(doctype=REGISTER, name=r.name, **values))
            doc.insert(ignore_permissions=True, set_name=r.name)

    def pending(self, target, target_doctype):
        return [self.get(row.name) for row in frappe.get_all(REGISTER,
            filters={"target_doctype": target_doctype, "target_reference": target, "state": "Pending"}, fields=["name"])]

    def latest(self, user, target, action, target_doctype):
        rows = frappe.get_all(REGISTER, filters={"requester": user, "target_doctype": target_doctype,
            "target_reference": target, "action": action}, fields=["name"], order_by="creation desc", limit_page_length=1)
        return self.get(rows[0].name) if rows else None

    def check_request_limit(self, user, now):
        if frappe.db.count(EVENT, {"requester": user, "event": "Email queued", "event_epoch": [">", now-3600]}) >= 10:
            raise PermissionError("Hourly request limit reached")

    def append_event(self, e):
        frappe.get_doc(dict(doctype=EVENT, authorization_request=e["request"], requester=e["requester"],
            target_reference=e["target"], target_doctype=e["target_doctype"], action=e["action"], effect=e["effect"], binding=e["binding"],
            policy_version=e["policy_version"], actor=frappe.session.user,
            generation=e["generation"], event=e["event"], outcome=e["outcome"], event_epoch=e["at"])).insert(ignore_permissions=True)

    def queue_mail(self, r, recipient, code):
        from zoneinfo import ZoneInfo
        if recipient != OWNER:
            raise PermissionError("Owner recipient is fixed")
        expiry = datetime.fromtimestamp(r.expires, ZoneInfo("Asia/Kolkata")).strftime("%d %b %Y %H:%M:%S IST")
        context = {"request_id": r.name, "requester": r.requester, "action": self.actions[r.action]["label"],
            "target": r.target, "effect": r.effect, "expiry_ist": expiry, "otp": code}
        template = frappe.get_doc("Email Template", "REDANCHOR Owner Authorization")
        rendered = template.get_formatted_email(context)
        # Subject must match locked policy, regardless of editable template subject.
        subject = f"{code} | REDANCHOR® Authorization | {self.actions[r.action]['label']}"
        from frappe.email.doctype.email_account.email_account import EmailAccount
        account = EmailAccount.find_outgoing(match_by_doctype=REGISTER, _raise_error=True)
        if int(account.get("always_use_account_name_as_sender_name") or 0):
            raise RuntimeError("Outgoing account enforces its own sender name; authorization email was not queued")
        # Native per-message From name; preserve the actual configured outgoing address/route.
        sender = formataddr(("REDANCHOR Systems", account.email_id))
        q = frappe.sendmail(recipients=[OWNER], sender=sender, subject=subject, message=rendered["message"],
            cc=[], bcc=[], delayed=True, reference_doctype=REGISTER, reference_name=r.name,
            communication=None, add_unsubscribe_link=False, redact_message_after_send=True)
        if not q:
            raise RuntimeError("Authorization email could not be queued")
        # Request ID only in job args; no plaintext code in background-job metadata.
        frappe.enqueue("redanchor_onboarding.owner_authorization.runtime.deliver", request_id=r.name,
            enqueue_after_commit=True)

    def scrub_mail(self, request_id):
        for row in frappe.get_all("Email Queue", filters={"reference_doctype": REGISTER, "reference_name": request_id}, fields=["name"]):
            scrub_queue(row.name, terminal=True)

    def pcr_unlock(self, user, r):
        doc = frappe.get_doc("Employee", r.target)
        doc.check_permission("write")
        self.snapshot(user, r.target)
        previous = getattr(frappe.local, "owner_otp_context", None)
        frappe.local.owner_otp_context = (_CONTEXT, r.name, r.target, user)
        try:
            doc.custom_bank_lock = 0
            doc.save()  # current PCR Employee Bank Lock script performs the existing resets/history
            if doc.get("custom_bank_lock") or doc.get("custom_bank_verified") or doc.get("custom_payment_clearance"):
                raise RuntimeError("PCR unlock postcondition failed")
        finally:
            frappe.local.owner_otp_context = previous


def guard_employee(doc, method=None):
    if not frappe.conf.get("owner_otp_enabled"):
        return
    if doc.name != frappe.conf.get("owner_otp_pilot_employee"):
        return
    old = doc.get_doc_before_save()
    if old and old.get("custom_bank_lock") and not doc.get("custom_bank_lock"):
        ctx = getattr(frappe.local, "owner_otp_context", None)
        if not ctx or ctx[0] is not _CONTEXT or ctx[2:] != (doc.name, frappe.session.user):
            frappe.throw("Use owner authorization to unlock bank details")
        if any(doc.get(f) != old.get(f) for f in ("bank_ac_no", "ifsc_code")):
            frappe.throw("Unlock cannot edit bank values")


def service():
    enabled()
    return Service(Store(), stamp)


def client_status(status):
    # Resolve only the server-fixed authorizer's public display name, never a client-supplied User.
    name = frappe.db.get_value("User", OWNER, "full_name") or "Authorized approver"
    return dict(status, server_now=stamp(), approver_name=name)


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=30, seconds=60, user_based=True)
def request_authorization(action_id, target):
    return client_status(service().request(frappe.session.user, action_id, target))


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=30, seconds=60, user_based=True)
def get_authorization_status(request_id):
    return client_status(service().status(frappe.session.user, request_id))


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=10, seconds=60, user_based=True)
def resend_authorization(request_id):
    return client_status(service().resend(frappe.session.user, request_id))


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=10, seconds=60, user_based=True)
def verify_and_execute(request_id, password):
    # Password field name avoids ordinary request trace capture; never echo input.
    return client_status(service().execute(frappe.session.user, request_id, password))


def scrub_queue(name, terminal=False):
    q = frappe.get_doc("Email Queue", name)
    if q.reference_doctype != REGISTER:
        return
    values = {"message": redact_mime(q.message), "error": ""}
    if terminal and q.status not in ("Sent", "Error"):
        values["status"] = "Error"  # cancel queued retries after revocation/expiry
    frappe.db.set_value("Email Queue", name, values, update_modified=False)


class AuthorizationEmailQueue(EmailQueue):
    def update_db(self, commit=False, **kwargs):
        if self.reference_doctype == REGISTER:
            # Sanitize native send traceback/result before its first database commit.
            if "error" in kwargs:
                kwargs["error"] = ""
            if kwargs.get("status") in ("Sent", "Error"):
                kwargs["message"] = redact_mime(self.message)
        return super().update_db(commit=commit, **kwargs)

    def redact_message(self):
        if self.reference_doctype == REGISTER:
            scrub_queue(self.name)
        else:
            super().redact_message()

    def send(self, *args, **kwargs):
        if self.reference_doctype != REGISTER:
            return super().send(*args, **kwargs)
        if not (frappe.conf.get("owner_otp_enabled") and frappe.conf.get("owner_otp_mail_retention_verified")):
            scrub_queue(self.name, terminal=True)
            return
        r = Store().get(self.reference_name)
        if r.state != "Pending" or stamp() >= r.expires:
            scrub_queue(self.name, terminal=True)
            return
        try:
            return super().send(*args, **kwargs)
        except Exception:
            # Native context already records retry/Error state. Never propagate raw SMTP traces.
            return None
        finally:
            self.reload()
            # Never retain SMTP trace text from an authorization send.
            frappe.db.set_value("Email Queue", self.name, "error", "", update_modified=False)
            if self.status in ("Sent", "Error"):
                scrub_queue(self.name, terminal=self.status == "Error")


def deliver(request_id):
    enabled()
    for row in frappe.get_all("Email Queue", filters={"reference_doctype": REGISTER,
            "reference_name": request_id, "status": ["in", ["Not Sent", "Partially Sent"]]}, fields=["name"]):
        frappe.get_doc("Email Queue", row.name).send()


def cleanup():
    # Works when activation is disabled too. Audit rows stay permanently code-free.
    if not frappe.db.exists("DocType", REGISTER):
        return
    for q in frappe.get_all("Email Queue", filters={"reference_doctype": REGISTER,
            "status": ["in", ["Sent", "Error"]]}, fields=["name"]):
        scrub_queue(q.name, terminal=True)
    s = Store()
    for row in frappe.get_all(REGISTER, filters={"state": "Pending", "expires_epoch": ["<=", stamp()]}, fields=["name"]):
        r = s.get(row.name)
        with s.atomic(r.requester, r.target, r.target_doctype):
            r = s.get(row.name)
            if r.state == "Pending" and stamp() >= r.expires:
                Service(s, stamp).close(r, "Expired")


def owner_permission(doc=None, user=None, ptype=None, **kwargs):
    return (user or frappe.session.user) == OWNER and ptype in (None, "read", "select", "report")


def guard_audit_update(doc, method=None):
    # Custom DocTypes return Document before override_doctype_class is consulted in v16.
    if not doc.is_new():
        frappe.throw("Authorization history is append-only")


def guard_audit_delete(doc, method=None):
    frappe.throw("Authorization history must be retained")


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=10, seconds=60, user_based=True)
def revoke_authorization(request_id):
    return service().revoke(frappe.session.user, request_id)


def owner_query(user=None):
    return "" if (user or frappe.session.user) == OWNER else "1=0"


def guard_mail_notification(doc, method=None):
    # Native SendMailContext failure notification embeds the raw subject. Mask BEFORE insertion.
    if doc.get("document_type") == "Email Queue" and doc.get("document_name"):
        ref = frappe.db.get_value("Email Queue", doc.document_name, "reference_doctype")
        if ref == REGISTER:
            doc.subject = "Owner authorization email delivery needs review"


def queue_permission(doc=None, user=None, ptype=None, **kwargs):
    if doc and doc.get("reference_doctype") == REGISTER:
        return (user or frappe.session.user) == OWNER and ptype in (None, "read", "select", "report")
    return True  # native permissions still apply to unrelated mail


def queue_query(user=None):
    if (user or frappe.session.user) == OWNER:
        return ""
    return "coalesce(`tabEmail Queue`.`reference_doctype`, '') != 'OTP Authorization Register'"


@frappe.whitelist(allow_guest=True)
def managed_mail_status(**data):
    """Preserve the installed managed-mail callback; scrub tagged mail in the status write.

    Unrelated mail delegates to the original implementation. No callback error/secret is
    copied into authorization records, notifications or returned data.
    """
    expected = frappe.get_site_config().get("sk_email_delivery_service")
    supplied = data.get("secret_key")
    if not isinstance(expected, str) or not expected or not isinstance(supplied, str):
        return
    if not hmac.compare_digest(expected, supplied):
        return
    name = frappe.db.get_value("Email Queue", {"message_id": data.get("message_id")}, "name")
    if not name:
        return
    q = frappe.get_doc("Email Queue", name)
    if q.reference_doctype != REGISTER:
        from email_delivery_service.controller import update_status
        return update_status(**data)
    # The native callback commits status/error before returning. Do both code-free in one
    # write instead, so failure delivery_message cannot reintroduce an OTP into ERP errors.
    values = {"status": "Error" if data.get("status") == "failed" else "Sent",
        "message": redact_mime(q.message), "error": ""}
    frappe.db.set_value("Email Queue", name, values, update_modified=False)
    frappe.db.commit()


def boot_session(bootinfo):
    bootinfo.owner_otp_enabled = bool(frappe.conf.get("owner_otp_enabled"))
    bootinfo.owner_otp_pilot_employee = frappe.conf.get("owner_otp_pilot_employee")
