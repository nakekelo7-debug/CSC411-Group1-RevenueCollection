"""Government of Eswatini - Relevant Ministry service system.

DFD processes handled here:
  1. Apply for Government Service       (citizen submits application)
  2. Determine Applicable Fee           (fee from the service catalogue)
  5. Confirm Payment and Process Application (ministry officer)

Status life-cycle of a service request:

  PENDING_PAYMENT -> PAID -> PAYMENT_VERIFIED -> APPROVED -> COMPLETED
                                       \\-> REJECTED
  PENDING_PAYMENT -> CANCELLED / EXPIRED
  (reconciled_at is stamped separately when ERS reconciles the day's takings)
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator

from ..common.audit import now_iso
from ..common.org_app import OrgContext, build_org_app
from ..common.refs import new_payment_reference
from ..common.security import require_org, require_roles
from .catalogue import SERVICES

SCHEMA = """
CREATE TABLE IF NOT EXISTS services (
  code TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  ministry TEXT NOT NULL,
  revenue_head TEXT NOT NULL,
  fee REAL NOT NULL CHECK (fee > 0),
  active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS service_requests (
  reference TEXT PRIMARY KEY,
  service_code TEXT NOT NULL REFERENCES services(code),
  service_name TEXT NOT NULL,
  ministry TEXT NOT NULL,
  revenue_head TEXT NOT NULL,
  payer_name TEXT NOT NULL,
  payer_id_number TEXT NOT NULL,
  payer_phone TEXT NOT NULL,
  quantity INTEGER NOT NULL DEFAULT 1,
  amount REAL NOT NULL,
  status TEXT NOT NULL,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  paid_at TEXT, receipt_no TEXT, eptc_txn_id TEXT, payment_branch TEXT,
  verified_at TEXT,
  reconciled_at TEXT,
  processed_at TEXT, processed_by TEXT, decision_note TEXT
);
CREATE TABLE IF NOT EXISTS sms_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  phone TEXT NOT NULL, message TEXT NOT NULL, sent_at TEXT NOT NULL
);
"""

ctx = OrgContext(
    "GOV",
    "Government of Eswatini - Service Ministries",
    SCHEMA,
    [
        ("gov.officer", "Thandeka Dlamini (Home Affairs)", "gov_officer", None),
        ("gov.admin", "Government IT Administrator", "admin", None),
    ],
)
db = ctx.db
for code, name, ministry, head, fee in SERVICES:
    db.run("INSERT OR IGNORE INTO services(code,name,ministry,revenue_head,fee) VALUES(?,?,?,?,?)", (code, name, ministry, head, fee))

app, api = build_org_app(
    ctx,
    "Relevant Ministry system: service catalogue and fees, applications, payment references, "
    "and processing of applications once ERS has verified payment.",
)

PAYMENT_WINDOW_DAYS = 30


# ------------------------------------------------------------------ repository
class RequestRepository:
    """Repository pattern: the only place SQL for service requests lives."""

    @staticmethod
    def get(ref: str) -> dict | None:
        return db.one("SELECT * FROM service_requests WHERE reference=?", (ref.strip().upper(),))

    @staticmethod
    def must_get(ref: str) -> dict:
        r = RequestRepository.get(ref)
        if not r:
            raise HTTPException(status_code=404, detail=f"Payment reference {ref} not found")
        return RequestRepository.refresh_expiry(r)

    @staticmethod
    def refresh_expiry(r: dict) -> dict:
        if r["status"] == "PENDING_PAYMENT" and r["expires_at"] < now_iso():
            db.run("UPDATE service_requests SET status='EXPIRED' WHERE reference=?", (r["reference"],))
            r["status"] = "EXPIRED"
        return r

    @staticmethod
    def set(ref: str, **fields) -> None:
        cols = ", ".join(f"{k}=?" for k in fields)
        db.run(f"UPDATE service_requests SET {cols} WHERE reference=?", (*fields.values(), ref))


async def _sms_consumer(msg: dict) -> None:
    """Point-to-point queue consumer: 'sends' an SMS (logged, not really sent)."""
    db.run("INSERT INTO sms_log(phone,message,sent_at) VALUES(?,?,?)", (msg["phone"], msg["message"], now_iso()))


ctx.broker.register_consumer("citizen.sms", _sms_consumer)


async def notify(phone: str, message: str) -> None:
    await ctx.broker.send_to_queue("citizen.sms", {"phone": phone, "message": message})


def mask(name: str) -> str:
    return " ".join(p[0] + "*" * (len(p) - 1) if len(p) > 1 else p for p in name.split())


# ------------------------------------------------------------------ models
class ApplicationIn(BaseModel):
    service_code: str = Field(min_length=3, max_length=3)
    payer_name: str = Field(min_length=3, max_length=80)
    payer_id_number: str = Field(min_length=6, max_length=20, description="National ID / passport / company reg. no.")
    payer_phone: str = Field(min_length=8, max_length=15)
    quantity: int = Field(default=1, ge=1, le=10)

    @field_validator("payer_name")
    @classmethod
    def name_ok(cls, v: str) -> str:
        v = " ".join(v.split())
        if not all(ch.isalpha() or ch in " '-." for ch in v):
            raise ValueError("name may contain letters, spaces, apostrophes and hyphens only")
        return v

    @field_validator("payer_phone")
    @classmethod
    def phone_ok(cls, v: str) -> str:
        digits = v.replace(" ", "").replace("+", "")
        if not digits.isdigit():
            raise ValueError("phone must contain digits only")
        return digits


class DecisionIn(BaseModel):
    note: str = Field(default="", max_length=300)


class FeeIn(BaseModel):
    fee: float = Field(gt=0, le=100000)


class EventIn(BaseModel):
    topic: str
    data: dict


# ------------------------------------------------------------------ DFD 1 + 2: apply, determine fee
@api.get("/services", tags=["catalogue"])
def list_services():
    return db.all("SELECT * FROM services WHERE active=1 ORDER BY ministry, name")


@api.put("/services/{code}/fee", tags=["catalogue"])
def update_fee(code: str, body: FeeIn, user=Depends(require_roles("admin"))):
    s = db.one("SELECT * FROM services WHERE code=?", (code.upper(),))
    if not s:
        raise HTTPException(404, "Unknown service")
    db.run("UPDATE services SET fee=? WHERE code=?", (body.fee, code.upper()))
    ctx.audit.record(user["sub"], "FEE_CHANGED", code.upper(), {"from": s["fee"], "to": body.fee})
    return db.one("SELECT * FROM services WHERE code=?", (code.upper(),))


@api.post("/service-requests", status_code=201, tags=["applications"])
async def apply(body: ApplicationIn):
    svc = db.one("SELECT * FROM services WHERE code=? AND active=1", (body.service_code.upper(),))
    if not svc:
        raise HTTPException(status_code=422, detail="Unknown or inactive service code")
    amount = round(svc["fee"] * body.quantity, 2)
    ref = new_payment_reference()
    while RequestRepository.get(ref):
        ref = new_payment_reference()
    expires = (datetime.now(timezone.utc) + timedelta(days=PAYMENT_WINDOW_DAYS)).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    db.run(
        """INSERT INTO service_requests(reference,service_code,service_name,ministry,revenue_head,payer_name,payer_id_number,
           payer_phone,quantity,amount,status,created_at,expires_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (ref, svc["code"], svc["name"], svc["ministry"], svc["revenue_head"], body.payer_name, body.payer_id_number.upper(),
         body.payer_phone, body.quantity, amount, "PENDING_PAYMENT", now_iso(), expires),
    )
    ctx.audit.record("citizen", "APPLICATION_CREATED", ref, {"service": svc["code"], "amount": amount})
    await notify(body.payer_phone, f"Gov.sz: Ref {ref} for {svc['name']}. Pay E{amount:.2f} at any EPTC post office before {expires[:10]}.")
    return {
        "reference": ref, "service": svc["name"], "ministry": svc["ministry"], "amount": amount, "currency": "SZL",
        "status": "PENDING_PAYMENT", "expires_at": expires,
        "instructions": "Present this reference at the Manzini or Mbabane Post Office counter and pay the exact amount.",
    }


@api.get("/service-requests/{ref}/track", tags=["applications"])
def track(ref: str):
    """Public status check: no personal details beyond a masked name."""
    r = RequestRepository.must_get(ref)
    return {
        "reference": r["reference"], "service": r["service_name"], "ministry": r["ministry"], "amount": r["amount"],
        "payer": mask(r["payer_name"]), "status": r["status"], "receipt_no": r["receipt_no"],
        "paid_at": r["paid_at"], "verified_at": r["verified_at"], "processed_at": r["processed_at"],
        "reconciled": bool(r["reconciled_at"]), "expires_at": r["expires_at"],
    }


# ------------------------------------------------------------------ organisation-to-organisation (signed)
@api.get("/payment-requests/{ref}", tags=["integration"])
def payment_request(ref: str, org: str = Depends(require_org("EPTC", "ERS"))):
    """Used by EPTC (before taking payment) and ERS (when verifying)."""
    r = RequestRepository.must_get(ref)
    ctx.audit.record(org, "PAYMENT_REQUEST_READ", r["reference"], {"status": r["status"]})
    keys = ("reference", "service_code", "service_name", "ministry", "revenue_head", "payer_name", "amount",
            "status", "expires_at", "receipt_no", "eptc_txn_id", "paid_at")
    return {k: r[k] for k in keys}


@api.post("/events/payment-recorded", tags=["integration"])
async def on_payment_recorded(ev: EventIn, org: str = Depends(require_org("EPTC"))):
    d = ev.data
    r = RequestRepository.must_get(d["reference"])
    if r["status"] == "PAID" and r["eptc_txn_id"] == d["txn_id"]:
        return {"ok": True, "duplicate": True}  # idempotent re-delivery
    if r["status"] != "PENDING_PAYMENT":
        raise HTTPException(409, f"Request is {r['status']}, cannot accept payment notice")
    RequestRepository.set(r["reference"], status="PAID", paid_at=d["paid_at"], receipt_no=d["receipt_no"],
                          eptc_txn_id=d["txn_id"], payment_branch=d["branch"])
    ctx.audit.record(org, "PAYMENT_RECORDED", r["reference"], {"receipt": d["receipt_no"], "amount": d["amount"]})
    return {"ok": True}


@api.post("/events/payment-verified", tags=["integration"])
async def on_payment_verified(ev: EventIn, org: str = Depends(require_org("ERS"))):
    d = ev.data
    r = RequestRepository.must_get(d["reference"])
    if d["result"] == "VERIFIED":
        if r["status"] == "PAID":
            RequestRepository.set(r["reference"], status="PAYMENT_VERIFIED", verified_at=d["verified_at"])
            await notify(r["payer_phone"], f"Gov.sz: Payment for {r['reference']} verified by ERS. Your application is now being processed.")
    ctx.audit.record(org, "PAYMENT_VERIFICATION_RECEIVED", r["reference"], {"result": d["result"], "reason": d.get("reason")})
    return {"ok": True}


@api.post("/events/reconciliation", tags=["integration"])
async def on_reconciliation(ev: EventIn, org: str = Depends(require_org("ERS"))):
    updated = 0
    for item in ev.data.get("items", []):
        if item["result"] == "RECONCILED" and RequestRepository.get(item["reference"]):
            RequestRepository.set(item["reference"].upper(), reconciled_at=ev.data["reconciled_at"])
            updated += 1
    ctx.audit.record(org, "RECONCILIATION_RECEIVED", ev.data.get("business_date", ""), {"updated": updated})
    return {"ok": True, "updated": updated}


# ------------------------------------------------------------------ DFD 5: ministry processes application
@api.get("/service-requests", tags=["ministry"])
def list_requests(status: str | None = Query(default=None), user=Depends(require_roles("gov_officer", "admin"))):
    for r in db.all("SELECT * FROM service_requests WHERE status='PENDING_PAYMENT'"):
        RequestRepository.refresh_expiry(r)
    if status:
        return db.all("SELECT * FROM service_requests WHERE status=? ORDER BY created_at DESC LIMIT 200", (status,))
    return db.all("SELECT * FROM service_requests ORDER BY created_at DESC LIMIT 200")


@api.get("/service-requests/{ref}", tags=["ministry"])
def get_request(ref: str, user=Depends(require_roles("gov_officer", "admin"))):
    return RequestRepository.must_get(ref)


def _decide(ref: str, user: dict, approve: bool, note: str) -> dict:
    r = RequestRepository.must_get(ref)
    if r["status"] != "PAYMENT_VERIFIED":
        raise HTTPException(409, f"Cannot process: status is {r['status']}. Payment must first be verified by ERS.")
    status = "APPROVED" if approve else "REJECTED"
    RequestRepository.set(r["reference"], status=status, processed_at=now_iso(), processed_by=user["sub"], decision_note=note)
    ctx.audit.record(user["sub"], f"APPLICATION_{status}", r["reference"], {"note": note})
    return RequestRepository.must_get(ref)


@api.post("/service-requests/{ref}/approve", tags=["ministry"])
async def approve(ref: str, body: DecisionIn, user=Depends(require_roles("gov_officer"))):
    r = _decide(ref, user, True, body.note)
    await notify(r["payer_phone"], f"Gov.sz: {r['service_name']} ({r['reference']}) approved. Collect at the ministry office.")
    return r


@api.post("/service-requests/{ref}/reject", tags=["ministry"])
async def reject(ref: str, body: DecisionIn, user=Depends(require_roles("gov_officer"))):
    if not body.note.strip():
        raise HTTPException(422, "A reason is required when rejecting")
    r = _decide(ref, user, False, body.note)
    await notify(r["payer_phone"], f"Gov.sz: {r['reference']} was not approved: {body.note}")
    return r


@api.post("/service-requests/{ref}/complete", tags=["ministry"])
def complete(ref: str, user=Depends(require_roles("gov_officer"))):
    r = RequestRepository.must_get(ref)
    if r["status"] != "APPROVED":
        raise HTTPException(409, f"Only APPROVED requests can be completed (status is {r['status']})")
    RequestRepository.set(r["reference"], status="COMPLETED")
    ctx.audit.record(user["sub"], "SERVICE_DELIVERED", r["reference"], {})
    return RequestRepository.must_get(ref)


@api.post("/service-requests/{ref}/cancel", tags=["ministry"])
def cancel(ref: str, user=Depends(require_roles("gov_officer"))):
    r = RequestRepository.must_get(ref)
    if r["status"] != "PENDING_PAYMENT":
        raise HTTPException(409, "Only unpaid requests can be cancelled")
    RequestRepository.set(r["reference"], status="CANCELLED")
    ctx.audit.record(user["sub"], "APPLICATION_CANCELLED", r["reference"], {})
    return RequestRepository.must_get(ref)


@api.get("/dashboard", tags=["ministry"])
def dashboard(user=Depends(require_roles("gov_officer", "admin"))):
    by_status = db.all("SELECT status, COUNT(*) n, ROUND(SUM(amount),2) total FROM service_requests GROUP BY status")
    sms = db.all("SELECT * FROM sms_log ORDER BY id DESC LIMIT 15")
    return {"by_status": by_status, "recent_sms": sms}


app.include_router(api)
