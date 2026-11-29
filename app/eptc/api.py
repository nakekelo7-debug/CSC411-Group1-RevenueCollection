"""EPTC - Authorised Payment Channel (post-office counters).

DFD process 3: "Pay through Authorised Channel".

The cashier looks up a Government payment reference, takes payment by cash,
card or MoMo, prints a receipt and the payment notice is published to the
Government and ERS. At the end of the day EPTC sends ERS an XML settlement
file for reconciliation.

Safeguards:
* reference check digit validated locally before any network call
* reference confirmed live with the Government system (exists, unpaid, not expired)
* exact amount only (no part payments)
* Idempotency-Key header: a double-click or network retry never charges twice
* UNIQUE index: at most one successful payment per reference (HTTP 409 otherwise)
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

from fastapi import Depends, Header, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ..common.audit import now_iso
from ..common.config import get_settings
from ..common.org_app import OrgContext, build_org_app
from ..common.peer import PeerError, peer
from ..common.refs import is_well_formed, receipt_number
from ..common.security import require_org, require_roles
from ..common.xmlutil import build_settlement
from .payment_methods import PaymentDeclined, get_strategy

SCHEMA = """
CREATE TABLE IF NOT EXISTS branches (code TEXT PRIMARY KEY, name TEXT NOT NULL, receipt_seq INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS transactions (
  txn_id TEXT PRIMARY KEY,
  reference TEXT NOT NULL,
  service_name TEXT NOT NULL,
  payer_name TEXT NOT NULL,
  amount REAL NOT NULL,
  method TEXT NOT NULL,
  method_ref TEXT NOT NULL,
  tendered REAL NOT NULL,
  change_given REAL NOT NULL,
  branch TEXT NOT NULL REFERENCES branches(code),
  cashier TEXT NOT NULL,
  receipt_no TEXT NOT NULL UNIQUE,
  status TEXT NOT NULL DEFAULT 'PAID',
  business_date TEXT NOT NULL,
  paid_at TEXT NOT NULL,
  settlement_status TEXT NOT NULL DEFAULT 'UNSETTLED'
);
CREATE UNIQUE INDEX IF NOT EXISTS one_paid_per_reference ON transactions(reference) WHERE status='PAID';
CREATE TABLE IF NOT EXISTS idempotency (key TEXT PRIMARY KEY, response TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS settlements_sent (
  business_date TEXT PRIMARY KEY, sent_at TEXT NOT NULL, count INTEGER NOT NULL, total REAL NOT NULL, ers_result TEXT
);
"""

ctx = OrgContext(
    "EPTC",
    "Eswatini Posts and Telecommunications Corporation",
    SCHEMA,
    [
        ("eptc.manzini", "Sipho Mamba (Manzini Post Office)", "eptc_cashier", "MZ"),
        ("eptc.mbabane", "Nomsa Shongwe (Mbabane Post Office)", "eptc_cashier", "MB"),
        ("eptc.supervisor", "Counter Supervisor", "eptc_supervisor", "MB"),
        ("eptc.admin", "EPTC IT Administrator", "admin", None),
    ],
)
db = ctx.db
db.run("INSERT OR IGNORE INTO branches(code,name) VALUES('MZ','Manzini Post Office')")
db.run("INSERT OR IGNORE INTO branches(code,name) VALUES('MB','Mbabane Post Office')")

app, api = build_org_app(
    ctx,
    "Post-office payment channel: reference lookup, counter payments (cash/card/MoMo), receipts, "
    "and the daily XML settlement file sent to ERS.",
)

SZ_TZ = timezone(timedelta(hours=2))


def business_date() -> str:
    return datetime.now(SZ_TZ).date().isoformat()


class PaymentIn(BaseModel):
    reference: str = Field(min_length=15, max_length=20)
    method: str = Field(pattern="^(CASH|CARD|MOMO)$")
    amount: float = Field(gt=0)
    tendered: float | None = None
    card_last4: str | None = None
    momo_number: str | None = None


class EventIn(BaseModel):
    topic: str
    data: dict


def _check_format(ref: str) -> str:
    ref = ref.strip().upper()
    if not is_well_formed(ref):
        raise HTTPException(422, "Reference is mistyped (check digit does not match). Please re-enter it.")
    return ref


async def _gov_lookup(ref: str) -> dict:
    try:
        return await peer("EPTC", "GOV").get(f"/api/v1/payment-requests/{ref}")
    except PeerError as e:
        if e.status == 404:
            raise HTTPException(404, f"Reference {ref} does not exist in the Government system")
        raise HTTPException(502 if e.status >= 500 else e.status, f"Government system: {e.detail}")


async def _print_receipt(text: str) -> None:
    """Unit 3 - network programming: send the receipt to a TCP receipt printer if configured."""
    target = get_settings().receipt_printer
    if not target:
        return
    host, _, port = target.partition(":")
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, int(port or 9100)), timeout=2)
        writer.write(text.encode() + b"\n\x1dV\x00")  # ESC/POS 'cut paper'
        await writer.drain()
        writer.close()
    except (OSError, asyncio.TimeoutError):
        pass  # printing must never block a payment


def _receipt_text(t: dict) -> str:
    lines = [
        "ESWATINI POSTS & TELECOMMUNICATIONS", f"{t['branch_name']}", "GOVERNMENT SERVICE PAYMENT", "-" * 36,
        f"Receipt : {t['receipt_no']}", f"Ref     : {t['reference']}", f"Service : {t['service_name'][:26]}",
        f"Payer   : {t['payer_name'][:26]}", f"Method  : {t['method']}" + ("" if t['method_ref'] == t['method'] else f" {t['method_ref']}"),
        f"AMOUNT  : E{t['amount']:.2f}", f"Tendered: E{t['tendered']:.2f}  Change: E{t['change_given']:.2f}",
        f"Date    : {t['paid_at']}", f"Cashier : {t['cashier']}", "-" * 36,
        "Payment passed to ERS for verification.", "Keep this receipt as proof of payment.",
    ]
    return "\n".join(lines)


# ------------------------------------------------------------------ counter operations
@api.get("/references/{ref}", tags=["counter"])
async def lookup(ref: str, user=Depends(require_roles("eptc_cashier", "eptc_supervisor"))):
    ref = _check_format(ref)
    g = await _gov_lookup(ref)
    payable = g["status"] == "PENDING_PAYMENT"
    reason = None if payable else {
        "PAID": "Already paid", "PAYMENT_VERIFIED": "Already paid", "APPROVED": "Already paid", "COMPLETED": "Already paid",
        "EXPIRED": "Reference expired - citizen must re-apply", "CANCELLED": "Application cancelled by ministry",
    }.get(g["status"], g["status"])
    return {**g, "payable": payable, "reason": reason}


@api.post("/payments", status_code=201, tags=["counter"])
async def take_payment(body: PaymentIn, user=Depends(require_roles("eptc_cashier")),
                       idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")):
    if idempotency_key:
        prev = db.one("SELECT response FROM idempotency WHERE key=?", (idempotency_key,))
        if prev:
            return {**json.loads(prev["response"]), "replayed": True}
    ref = _check_format(body.reference)
    local = db.one("SELECT receipt_no FROM transactions WHERE reference=? AND status='PAID'", (ref,))
    if local:
        raise HTTPException(409, f"Duplicate payment blocked: {ref} was already paid (receipt {local['receipt_no']})")
    g = await _gov_lookup(ref)
    if g["status"] != "PENDING_PAYMENT":
        raise HTTPException(409, f"Reference is {g['status']} - payment not accepted")
    if round(body.amount, 2) != round(g["amount"], 2):
        raise HTTPException(422, f"Amount must be exactly E{g['amount']:.2f} (no part or over-payments)")
    try:
        auth = get_strategy(body.method).authorise(g["amount"], body.model_dump())
    except PaymentDeclined as e:
        raise HTTPException(402, str(e))

    branch = user_branch(user)
    paid_at = now_iso()
    try:
        with db.tx() as c:
            c.execute("UPDATE branches SET receipt_seq=receipt_seq+1 WHERE code=?", (branch,))
            seq = c.execute("SELECT receipt_seq FROM branches WHERE code=?", (branch,)).fetchone()[0]
            txn_id = f"TXN{datetime.now(SZ_TZ):%y%m%d}{branch}{seq:05d}"
            rno = receipt_number(branch, seq)
            c.execute(
                """INSERT INTO transactions(txn_id,reference,service_name,payer_name,amount,method,method_ref,tendered,
                   change_given,branch,cashier,receipt_no,business_date,paid_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (txn_id, ref, g["service_name"], g["payer_name"], g["amount"], body.method, auth["method_ref"],
                 auth["tendered"], auth["change"], branch, user["sub"], rno, business_date(), paid_at),
            )
    except Exception as exc:
        if "UNIQUE" in str(exc):
            raise HTTPException(409, f"Duplicate payment blocked: {ref} was already paid")
        raise
    ctx.audit.record(user["sub"], "PAYMENT_TAKEN", ref, {"receipt": rno, "amount": g["amount"], "method": body.method})

    notice = {"reference": ref, "txn_id": txn_id, "receipt_no": rno, "amount": g["amount"], "method": body.method,
              "branch": branch, "paid_at": paid_at, "service_code": g["service_code"], "revenue_head": g["revenue_head"],
              "ministry": g["ministry"], "business_date": business_date()}
    deliveries = await ctx.broker.publish("payment.recorded", notice)
    t = receipt(rno, user)
    await _print_receipt(t["receipt_text"])
    response = {**t, "deliveries": deliveries}
    if idempotency_key:
        db.run("INSERT OR IGNORE INTO idempotency(key,response,created_at) VALUES(?,?,?)", (idempotency_key, json.dumps(response), now_iso()))
    return response


def user_branch(user: dict) -> str:
    u = db.one("SELECT branch FROM users WHERE username=?", (user["sub"],))
    return (u and u["branch"]) or "MB"


@api.get("/receipts/{receipt_no}", tags=["counter"])
def receipt(receipt_no: str, user=Depends(require_roles("eptc_cashier", "eptc_supervisor"))):
    t = db.one("SELECT t.*, b.name branch_name FROM transactions t JOIN branches b ON b.code=t.branch WHERE receipt_no=?", (receipt_no,))
    if not t:
        raise HTTPException(404, "Receipt not found")
    return {**t, "receipt_text": _receipt_text(t)}


@api.get("/receipts/{receipt_no}/verify", tags=["public"])
def verify_receipt(receipt_no: str):
    """Anyone (e.g. a ministry clerk) can check a paper receipt is genuine."""
    t = db.one("SELECT receipt_no, reference, amount, branch, paid_at, status, settlement_status FROM transactions WHERE receipt_no=?", (receipt_no,))
    if not t:
        raise HTTPException(404, "No such receipt - it may be forged")
    return {**t, "genuine": True}


@api.get("/transactions", tags=["counter"])
def transactions(date: str | None = Query(default=None), user=Depends(require_roles("eptc_cashier", "eptc_supervisor", "admin"))):
    d = date or business_date()
    rows = db.all("SELECT * FROM transactions WHERE business_date=? ORDER BY paid_at DESC", (d,))
    return {"business_date": d, "count": len(rows), "total": round(sum(r["amount"] for r in rows), 2), "transactions": rows}


# ------------------------------------------------------------------ settlement (XML) to ERS
def _settlement_xml(d: str) -> bytes:
    rows = db.all("SELECT * FROM transactions WHERE business_date=? AND status='PAID' ORDER BY paid_at", (d,))
    return build_settlement(d, now_iso(), rows)


@api.get("/settlements/{date}.xml", tags=["settlement"])
def settlement_xml(date: str, user=Depends(require_roles("eptc_supervisor", "admin"))):
    return Response(_settlement_xml(date), media_type="application/xml")


class SubmitIn(BaseModel):
    xml: str | None = Field(default=None, description="Optional edited XML (to demonstrate discrepancy detection)")


@api.post("/settlements/{date}/submit", tags=["settlement"])
async def submit_settlement(date: str, body: SubmitIn | None = None, user=Depends(require_roles("eptc_supervisor"))):
    xml = body.xml.encode() if body and body.xml else _settlement_xml(date)
    try:
        result = await peer("EPTC", "ERS").post("/api/v1/settlements", content=xml, headers={"Content-Type": "application/xml"})
    except PeerError as e:
        raise HTTPException(e.status if e.status < 500 else 502, f"ERS rejected settlement: {e.detail}")
    db.run("INSERT OR REPLACE INTO settlements_sent(business_date,sent_at,count,total,ers_result) VALUES(?,?,?,?,?)",
           (date, now_iso(), result["count"], result["declared_total"], result["status"]))
    ctx.audit.record(user["sub"], "SETTLEMENT_SUBMITTED", date, {"status": result["status"]})
    return result


# ------------------------------------------------------------------ events from ERS
@api.get("/transactions/by-reference/{ref}", tags=["integration"])
def txn_for_ers(ref: str, org: str = Depends(require_org("ERS"))):
    t = db.one("SELECT * FROM transactions WHERE reference=? AND status='PAID'", (ref.upper(),))
    if not t:
        raise HTTPException(404, "No EPTC payment for this reference")
    return t


@api.post("/events/reconciliation", tags=["integration"])
def on_reconciliation(ev: EventIn, org: str = Depends(require_org("ERS"))):
    n = 0
    for item in ev.data.get("items", []):
        status = "SETTLED" if item["result"] == "RECONCILED" else "QUERIED"
        n += db.run("UPDATE transactions SET settlement_status=? WHERE reference=? AND status='PAID'", (status, item["reference"]))
    ctx.audit.record(org, "RECONCILIATION_RECEIVED", ev.data.get("business_date", ""), {"items": len(ev.data.get("items", []))})
    return {"ok": True}


app.include_router(api)
