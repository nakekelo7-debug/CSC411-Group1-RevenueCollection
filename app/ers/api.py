"""ERS - Eswatini Revenue Service: records, verifies, reconciles and reports.

DFD processes handled here:
  4. Record and Verify Payment (ERS)           -> D1 Payments DB (collections)
  6. Reconcile Transactions and Report Revenue -> D2 Transaction Log (settlements)
     reports go to Government Authorities (Ministry of Finance)

Verification rules (run the moment EPTC's payment notice arrives):
  V1 the reference exists in the Government system
  V2 the application is still payable (not cancelled / expired)
  V3 amount collected == fee determined by the ministry
  V4 EPTC confirms the same transaction, receipt and amount (three-way match)
  V5 only one collection per reference (duplicates rejected)

Reconciliation rules (end of day, against EPTC's XML settlement file):
  R1 the file is well-formed and valid against settlement.xsd
  R2 header count and total equal the sum of the lines
  R3 every line matches a VERIFIED collection (receipt + amount)
  R4 every VERIFIED collection of that day appears in the file
"""
from __future__ import annotations

import json

from fastapi import Depends, HTTPException, Query, Request
from pydantic import BaseModel

from ..common.audit import now_iso
from ..common.org_app import OrgContext, build_org_app
from ..common.peer import PeerError, peer
from ..common.security import require_org, require_roles
from ..common.xmlutil import SettlementError, parse_settlement
from . import soap

SCHEMA = """
CREATE TABLE IF NOT EXISTS collections (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  reference TEXT NOT NULL UNIQUE,
  txn_id TEXT NOT NULL,
  receipt_no TEXT NOT NULL,
  amount REAL NOT NULL,
  method TEXT NOT NULL,
  branch TEXT NOT NULL,
  service_code TEXT, ministry TEXT, revenue_head TEXT,
  business_date TEXT NOT NULL,
  paid_at TEXT NOT NULL,
  received_at TEXT NOT NULL,
  status TEXT NOT NULL,            -- VERIFIED, EXCEPTION, RECONCILED
  checks TEXT NOT NULL DEFAULT '[]',
  reason TEXT,
  verified_at TEXT,
  reconciled_at TEXT,
  settlement_id INTEGER
);
CREATE TABLE IF NOT EXISTS settlements (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  business_date TEXT NOT NULL,
  received_at TEXT NOT NULL,
  declared_count INTEGER NOT NULL,
  declared_total REAL NOT NULL,
  matched INTEGER NOT NULL,
  status TEXT NOT NULL,            -- MATCHED, DISCREPANCY
  discrepancies TEXT NOT NULL,
  xml TEXT NOT NULL
);
"""

ctx = OrgContext(
    "ERS",
    "Eswatini Revenue Service",
    SCHEMA,
    [
        ("ers.officer", "Bongani Nxumalo (Revenue Accounting)", "ers_officer", None),
        ("mof.analyst", "Lindiwe Simelane (Ministry of Finance - Treasury)", "mof_officer", None),
        ("ers.admin", "ERS IT Administrator", "admin", None),
    ],
)
db = ctx.db

app, api = build_org_app(
    ctx,
    "Revenue authority: records and verifies every payment notice, reconciles EPTC's daily XML settlement, "
    "and reports revenue to the Ministry of Finance. Also exposes a SOAP/WSDL interface.",
)


class EventIn(BaseModel):
    topic: str
    data: dict


# ------------------------------------------------------------------ DFD 4: record and verify
async def verify_collection(n: dict) -> tuple[str, list[dict], str | None]:
    checks: list[dict] = []

    def check(rule: str, ok: bool, note: str) -> bool:
        checks.append({"rule": rule, "passed": ok, "note": note})
        return ok

    try:
        g = await peer("ERS", "GOV").get(f"/api/v1/payment-requests/{n['reference']}")
    except PeerError as e:
        check("V1 reference exists at ministry", False, f"Government says {e.status}: {e.detail}")
        return "EXCEPTION", checks, "Unknown reference"
    check("V1 reference exists at ministry", True, g["service_name"])
    payable = g["status"] in ("PENDING_PAYMENT", "PAID") and (g["eptc_txn_id"] in (None, n["txn_id"]))
    if not check("V2 application payable", payable, f"ministry status {g['status']}"):
        return "EXCEPTION", checks, f"Application status is {g['status']}"
    if not check("V3 amount equals fee", round(g["amount"], 2) == round(n["amount"], 2), f"due E{g['amount']:.2f}, collected E{n['amount']:.2f}"):
        return "EXCEPTION", checks, "Amount differs from fee"
    try:
        t = await peer("ERS", "EPTC").get(f"/api/v1/transactions/by-reference/{n['reference']}")
        same = t["receipt_no"] == n["receipt_no"] and round(t["amount"], 2) == round(n["amount"], 2) and t["txn_id"] == n["txn_id"]
        check("V4 EPTC confirms transaction", same, f"EPTC receipt {t['receipt_no']}")
        if not same:
            return "EXCEPTION", checks, "EPTC record does not match notice"
    except PeerError as e:
        check("V4 EPTC confirms transaction", False, f"EPTC says {e.status}: {e.detail}")
        return "EXCEPTION", checks, "EPTC has no matching transaction"
    check("V5 single collection per reference", True, "no earlier collection")
    return "VERIFIED", checks, None


@api.post("/collections", status_code=201, tags=["integration"])
async def receive_collection(ev: EventIn, org: str = Depends(require_org("EPTC"))):
    n = ev.data
    existing = db.one("SELECT * FROM collections WHERE reference=?", (n["reference"],))
    if existing:
        if existing["txn_id"] == n["txn_id"]:
            return {"ok": True, "duplicate": True, "status": existing["status"]}
        raise HTTPException(409, "V5 failed: a different collection already exists for this reference")
    status, checks, reason = await verify_collection(n)
    now = now_iso()
    db.run(
        """INSERT INTO collections(reference,txn_id,receipt_no,amount,method,branch,service_code,ministry,revenue_head,
           business_date,paid_at,received_at,status,checks,reason,verified_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (n["reference"], n["txn_id"], n["receipt_no"], n["amount"], n["method"], n["branch"], n.get("service_code"),
         n.get("ministry"), n.get("revenue_head"), n["business_date"], n["paid_at"], now, status, json.dumps(checks),
         reason, now if status == "VERIFIED" else None),
    )
    ctx.audit.record(org, f"COLLECTION_{status}", n["reference"], {"receipt": n["receipt_no"], "reason": reason})
    await ctx.broker.publish("payment.verified", {"reference": n["reference"], "result": status, "reason": reason, "verified_at": now})
    return {"ok": True, "status": status, "checks": checks}


@api.get("/collections", tags=["revenue"])
def list_collections(status: str | None = None, date: str | None = None, user=Depends(require_roles("ers_officer", "admin"))):
    q, p = "SELECT * FROM collections WHERE 1=1", []
    if status:
        q += " AND status=?"; p.append(status)
    if date:
        q += " AND business_date=?"; p.append(date)
    rows = db.all(q + " ORDER BY id DESC LIMIT 300", tuple(p))
    for r in rows:
        r["checks"] = json.loads(r["checks"])
    return rows


@api.post("/collections/{ref}/reverify", tags=["revenue"])
async def reverify(ref: str, user=Depends(require_roles("ers_officer"))):
    c = db.one("SELECT * FROM collections WHERE reference=?", (ref.upper(),))
    if not c:
        raise HTTPException(404, "No collection for this reference")
    if c["status"] != "EXCEPTION":
        raise HTTPException(409, f"Collection is {c['status']}; only exceptions can be re-verified")
    status, checks, reason = await verify_collection(c)
    db.run("UPDATE collections SET status=?, checks=?, reason=?, verified_at=? WHERE id=?",
           (status, json.dumps(checks), reason, now_iso() if status == "VERIFIED" else None, c["id"]))
    ctx.audit.record(user["sub"], "COLLECTION_REVERIFIED", c["reference"], {"result": status})
    if status == "VERIFIED":
        await ctx.broker.publish("payment.verified", {"reference": c["reference"], "result": status, "reason": None, "verified_at": now_iso()})
    return {"status": status, "checks": checks, "reason": reason}


# ------------------------------------------------------------------ DFD 6: reconcile (XML settlement)
@api.post("/settlements", tags=["integration"])
async def receive_settlement(request: Request, org: str = Depends(require_org("EPTC"))):
    raw = await request.body()
    try:
        s = parse_settlement(raw)  # R1
    except SettlementError as e:
        ctx.audit.record(org, "SETTLEMENT_REJECTED", "xml", {"error": str(e)[:200]})
        raise HTTPException(422, f"R1 failed: {e}")
    d = s["business_date"]
    issues: list[dict] = []
    line_total = round(sum(t["amount"] for t in s["transactions"]), 2)
    if s["count"] != len(s["transactions"]) or round(s["total"], 2) != line_total:  # R2
        issues.append({"rule": "R2", "reference": "-", "issue": f"Header says {s['count']} txns / E{s['total']:.2f}; lines add up to {len(s['transactions'])} / E{line_total:.2f}"})
    matched_refs, seen = [], set()
    for t in s["transactions"]:  # R3
        c = db.one("SELECT * FROM collections WHERE reference=?", (t["reference"],))
        if t["reference"] in seen:
            issues.append({"rule": "R3", "reference": t["reference"], "issue": "Listed twice in settlement file"})
        elif not c:
            issues.append({"rule": "R3", "reference": t["reference"], "issue": "In settlement but ERS never received a payment notice"})
        elif c["receipt_no"] != t["receipt_no"] or round(c["amount"], 2) != round(t["amount"], 2):
            issues.append({"rule": "R3", "reference": t["reference"], "issue": f"Mismatch: ERS has {c['receipt_no']} E{c['amount']:.2f}, file has {t['receipt_no']} E{t['amount']:.2f}"})
        elif c["status"] == "EXCEPTION":
            issues.append({"rule": "R3", "reference": t["reference"], "issue": f"Collection failed verification: {c['reason']}"})
        else:
            matched_refs.append(t["reference"])
        seen.add(t["reference"])
    for c in db.all("SELECT reference FROM collections WHERE business_date=? AND status IN ('VERIFIED','RECONCILED')", (d,)):  # R4
        if c["reference"] not in seen:
            issues.append({"rule": "R4", "reference": c["reference"], "issue": "Verified by ERS but missing from EPTC settlement"})
    status = "MATCHED" if not issues else "DISCREPANCY"
    now = now_iso()
    sid = db.run(
        "INSERT INTO settlements(business_date,received_at,declared_count,declared_total,matched,status,discrepancies,xml) VALUES(?,?,?,?,?,?,?,?)",
        (d, now, s["count"], s["total"], len(matched_refs), status, json.dumps(issues), raw.decode("utf-8", "replace")),
    )
    for ref in matched_refs:
        db.run("UPDATE collections SET status='RECONCILED', reconciled_at=?, settlement_id=? WHERE reference=? AND status!='RECONCILED'", (now, sid, ref))
    ctx.audit.record(org, f"SETTLEMENT_{status}", d, {"matched": len(matched_refs), "issues": len(issues)})
    items = [{"reference": r, "result": "RECONCILED"} for r in matched_refs] + [
        {"reference": i["reference"], "result": "QUERIED"} for i in issues if i["reference"] != "-"]
    await ctx.broker.publish("reconciliation.completed", {"business_date": d, "reconciled_at": now, "items": items})
    return {"settlement_id": sid, "business_date": d, "status": status, "count": s["count"], "declared_total": s["total"],
            "reconciled": len(matched_refs), "discrepancies": issues}


@api.get("/settlements", tags=["revenue"])
def list_settlements(user=Depends(require_roles("ers_officer", "admin"))):
    rows = db.all("SELECT id,business_date,received_at,declared_count,declared_total,matched,status,discrepancies FROM settlements ORDER BY id DESC LIMIT 50")
    for r in rows:
        r["discrepancies"] = json.loads(r["discrepancies"])
    return rows


# ------------------------------------------------------------------ DFD 6: report revenue to Government Authorities
def revenue_summary(date_from: str, date_to: str) -> dict:
    where = "business_date BETWEEN ? AND ? AND status IN ('VERIFIED','RECONCILED')"
    p = (date_from, date_to)
    total = db.one(f"SELECT COUNT(*) n, ROUND(COALESCE(SUM(amount),0),2) total FROM collections WHERE {where}", p)
    rec = db.one(f"SELECT ROUND(COALESCE(SUM(amount),0),2) total FROM collections WHERE {where} AND status='RECONCILED'", p)
    return {
        "from": date_from, "to": date_to, "transactions": total["n"], "total_collected": total["total"],
        "total_reconciled": rec["total"],
        "by_revenue_head": db.all(f"SELECT revenue_head, COUNT(*) n, ROUND(SUM(amount),2) total FROM collections WHERE {where} GROUP BY revenue_head ORDER BY total DESC", p),
        "by_ministry": db.all(f"SELECT ministry, COUNT(*) n, ROUND(SUM(amount),2) total FROM collections WHERE {where} GROUP BY ministry ORDER BY total DESC", p),
        "by_branch": db.all(f"SELECT branch, COUNT(*) n, ROUND(SUM(amount),2) total FROM collections WHERE {where} GROUP BY branch", p),
        "by_method": db.all(f"SELECT method, COUNT(*) n, ROUND(SUM(amount),2) total FROM collections WHERE {where} GROUP BY method", p),
        "exceptions": db.one("SELECT COUNT(*) n FROM collections WHERE business_date BETWEEN ? AND ? AND status='EXCEPTION'", p)["n"],
    }


@api.get("/reports/revenue", tags=["revenue"])
def revenue_report(date_from: str = Query(alias="from"), date_to: str = Query(alias="to"),
                   user=Depends(require_roles("ers_officer", "mof_officer", "admin"))):
    ctx.audit.record(user["sub"], "REVENUE_REPORT_VIEWED", f"{date_from}..{date_to}", {})
    return revenue_summary(date_from, date_to)


# ------------------------------------------------------------------ test support: fault injection
class FaultIn(BaseModel):
    reference: str
    amount: float


@api.post("/admin/inject-faulty-notice", tags=["system"])
async def inject(body: FaultIn, user=Depends(require_roles("admin"))):
    """Simulates a corrupted payment notice so the exception path can be demonstrated."""
    from datetime import datetime, timedelta, timezone
    fake = {"reference": body.reference.upper(), "txn_id": "TXN-FORGED", "receipt_no": "EPTC-XX-0000-000000",
            "amount": body.amount, "method": "CASH", "branch": "MB", "paid_at": now_iso(),
            "business_date": datetime.now(timezone(timedelta(hours=2))).date().isoformat()}
    if db.one("SELECT 1 FROM collections WHERE reference=?", (fake["reference"],)):
        raise HTTPException(409, "A collection already exists for this reference")
    status, checks, reason = await verify_collection(fake)
    now = now_iso()
    db.run("""INSERT INTO collections(reference,txn_id,receipt_no,amount,method,branch,business_date,paid_at,received_at,status,checks,reason)
              VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
           (fake["reference"], fake["txn_id"], fake["receipt_no"], fake["amount"], "CASH", "MB", fake["business_date"],
            fake["paid_at"], now, status, json.dumps(checks), reason))
    ctx.audit.record(user["sub"], "FAULT_INJECTED", fake["reference"], {"result": status})
    return {"status": status, "checks": checks, "reason": reason}


app.include_router(api)
soap.mount(app, ctx, revenue_summary)
