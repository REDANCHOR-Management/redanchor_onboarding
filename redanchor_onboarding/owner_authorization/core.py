"""Central authorization policy. No Frappe, network, or mail transport dependency."""
from dataclasses import dataclass, asdict
import hashlib
import hmac
import json
import secrets
import uuid

OWNER = "info@redanchor.in"
ACTION = "PCR_BANK_UNLOCK"
EFFECT = "Unlock bank details; reset PCR verification and payment clearance; require fresh verification. Bank account and IFSC are not edited."
TTL = 600
MAX_ATTEMPTS = 5
MAX_RESENDS = 3

@dataclass
class Request:
    name: str
    requester: str
    target: str
    action: str
    binding: str
    created: float
    expires: float
    last_send: float
    verifier: str
    generation: int = 1
    attempts: int = 0
    resends: int = 0
    state: str = "Pending"
    outcome: str = ""
    target_doctype: str = "Employee"
    effect: str = EFFECT
    policy_version: int = 1


def fingerprint(key, snapshot):
    raw = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), default=str)
    return hmac.new(key, ("RA-OTP-binding-v1:" + raw).encode(), hashlib.sha256).hexdigest()


def verifier(key, request, code):
    raw = f"RA-OTP-code-v1:{request.name}:{request.generation}:{request.requester}:{request.binding}:{code}"
    return hmac.new(key, raw.encode(), hashlib.sha256).hexdigest()


def safe_status(r):
    return {k: getattr(r, k) for k in ("name", "action", "target_doctype", "target", "effect", "state", "expires", "generation", "outcome")}


class Service:
    """Store transactions serialize requester + target; all action handlers are fixed server code.

    A new action adds an approved handler to registry, not a client-supplied callable.
    Failed responses return normally so attempts/events remain committed.
    """
    def __init__(self, store, clock, code=None):
        self.s, self.clock = store, clock
        self.code = code or (lambda: f"{secrets.randbelow(1_000_000):06d}")
        self.registry = getattr(store, "actions", {ACTION: {"doctype": "Employee", "effect": EFFECT, "version": 1, "handler": store.pcr_unlock}})

    def event(self, r, event, outcome=""):
        self.s.append_event({"request": r.name, "requester": r.requester,
            "target_doctype": r.target_doctype, "target": r.target,
            "action": r.action, "effect": r.effect, "binding": r.binding,
            "generation": r.generation, "policy_version": r.policy_version, "event": event,
            "outcome": outcome, "at": self.clock()})

    def close(self, r, state, outcome=""):
        r.state, r.outcome = state, outcome
        # Retain only the keyed digest on expiry to prevent numeric reuse on an explicit resend.
        # Expiry is enforced before verification; all other terminal states erase the digest.
        if state != "Expired":
            r.verifier = ""
        self.s.put(r)
        self.s.scrub_mail(r.name)
        self.event(r, state, outcome)

    def current(self, r, user):
        if r.requester != user:
            raise PermissionError("Request unavailable")
        if r.state != "Pending":
            return False
        if self.clock() >= r.expires:
            self.close(r, "Expired")
            return False
        definition = self.registry.get(r.action)
        if not definition or r.policy_version != definition["version"] or r.effect != definition["effect"] or r.target_doctype != definition["doctype"]:
            self.close(r, "Revoked", "Action policy changed")
            return False
        try:
            snapshot = self.s.snapshot(user, r.target, r.action)  # recheck ordinary permissions
        except PermissionError:
            self.close(r, "Revoked", "Permission or eligibility changed")
            return False
        if not hmac.compare_digest(r.binding, fingerprint(self.s.key, snapshot)):
            self.close(r, "Stale", "Record changed; request approval again")
            return False
        return True

    def issue(self, r, previous=None):
        code = self.code()
        if previous:
            for _ in range(10):
                if not hmac.compare_digest(previous.verifier, verifier(self.s.key, previous, code)):
                    break
                code = self.code()
            else:
                raise ValueError("Code refresh failed")
        if len(code) != 6 or not code.isascii() or not code.isdigit():
            raise ValueError("Invalid code generator")
        r.verifier = verifier(self.s.key, r, code)
        self.s.put(r)
        self.s.queue_mail(r, OWNER, code)  # only transient argument; never returned/logged
        self.event(r, "Email queued")

    def request(self, user, action, target):
        if user == "Guest" or action not in self.registry:
            raise PermissionError("Action unavailable")
        with self.s.atomic(user, target, self.registry[action]["doctype"]):
            snapshot = self.s.snapshot(user, target, action)
            now = self.clock()
            for r in self.s.pending(target, self.registry[action]["doctype"]):
                valid = self.current(r, r.requester)
                if valid:
                    if r.requester == user and r.action == action:
                        return safe_status(r)
                    raise PermissionError("An authorization request is already pending")
            previous = self.s.latest(user, target, action, self.registry[action]["doctype"])
            if previous and previous.state != "Consumed":
                # Opening/reopening is idempotent, including expired requests. Only resend issues mail.
                return safe_status(previous)
            self.s.check_request_limit(user, now)
            r = Request("AUTH-" + uuid.uuid4().hex, user, target, action,
                fingerprint(self.s.key, snapshot), now, now + TTL, now, "",
                target_doctype=self.registry[action]["doctype"], effect=self.registry[action]["effect"],
                policy_version=self.registry[action]["version"])
            self.event(r, "Requested")
            self.issue(r)
            return safe_status(r)

    def owned(self, user, request_id):
        r = self.s.get(request_id)
        if r.requester != user:
            raise PermissionError("Request unavailable")
        return r

    def status(self, user, request_id):
        r = self.owned(user, request_id)
        with self.s.atomic(user, r.target, r.target_doctype):
            r = self.owned(user, request_id)
            self.current(r, user)
            return safe_status(r)

    def resend(self, user, request_id):
        r = self.owned(user, request_id)
        with self.s.atomic(user, r.target, r.target_doctype):
            r = self.owned(user, request_id)
            now = self.clock()
            self.current(r, user)  # closes a just-expired generation without extending it
            if r.state == "Pending":
                return dict(safe_status(r), message="Resend is available after this code expires")
            if r.state != "Expired":
                return safe_status(r)
            if r.resends >= MAX_RESENDS:
                return dict(safe_status(r), message="Resend limit reached; contact the owner")
            definition = self.registry.get(r.action)
            if not definition or r.policy_version != definition["version"] or r.effect != definition["effect"] or r.target_doctype != definition["doctype"]:
                self.close(r, "Revoked", "Action policy changed")
                return safe_status(r)
            try:
                snapshot = self.s.snapshot(user, r.target, r.action)
            except PermissionError:
                self.close(r, "Revoked", "Permission or eligibility changed")
                return safe_status(r)
            if not hmac.compare_digest(r.binding, fingerprint(self.s.key, snapshot)):
                self.close(r, "Stale", "Record changed; new approval required")
                return safe_status(r)
            for other in self.s.pending(r.target, r.target_doctype):
                if other.name != r.name and self.current(other, other.requester):
                    raise PermissionError("An authorization request is already pending")
            self.s.check_request_limit(user, now)
            from copy import copy
            previous = copy(r)
            self.s.scrub_mail(r.name)
            r.state, r.outcome = "Pending", ""
            r.generation += 1
            r.resends += 1
            r.last_send = now
            r.expires = now + TTL
            # Attempts remain cumulative across resends. Resend must not reset guessing budget.
            self.event(r, "Refreshed")
            self.issue(r, previous)
            return safe_status(r)

    def execute(self, user, request_id, code):
        r = self.owned(user, request_id)
        with self.s.atomic(user, r.target, r.target_doctype):
            r = self.owned(user, request_id)
            if not self.current(r, user):
                return safe_status(r)
            r.attempts += 1
            candidate = code if isinstance(code, str) and len(code) == 6 and code.isascii() and code.isdigit() else ""
            if not candidate or not hmac.compare_digest(r.verifier, verifier(self.s.key, r, candidate)):
                if r.attempts >= MAX_ATTEMPTS:
                    self.close(r, "Locked", "Attempt limit reached")
                else:
                    self.s.put(r)
                    self.event(r, "Incorrect code")
                return dict(safe_status(r), message="Code invalid or unavailable")
            definition = self.registry.get(r.action)
            if not definition or r.policy_version != definition["version"] or r.effect != definition["effect"]:
                self.close(r, "Revoked", "Action policy changed")
                return safe_status(r)
            try:
                with self.s.action_savepoint():
                    definition["handler"](user, r)
            except Exception:
                self.close(r, "Failed", "Action rolled back; new approval required")
                return safe_status(r)
            self.close(r, "Consumed", "Approved action completed")
            return safe_status(r)

    def revoke(self, owner, request_id):
        if owner != OWNER:
            raise PermissionError("Owner only")
        r = self.s.get(request_id)
        with self.s.atomic(r.requester, r.target, r.target_doctype):
            r = self.s.get(request_id)
            if r.state == "Pending":
                self.close(r, "Revoked", "Revoked by owner")
            return safe_status(r)
