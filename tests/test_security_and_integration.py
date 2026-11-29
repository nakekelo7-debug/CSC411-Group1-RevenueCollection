"""Security, XML/SOAP and middleware tests."""
import json
import time

from app.common import refs
from app.common.security import hash_password, sign_request, verify_password
from app.common.xmlutil import SettlementError, build_settlement, parse_settlement

from .conftest import apply


# ---------------- unit tests
def test_unit_01_password_hash_roundtrip():
    h = hash_password("Demo@2026")
    assert h.startswith("pbkdf2_sha256$") and verify_password("Demo@2026", h) and not verify_password("wrong", h)


def test_unit_02_reference_check_digit():
    for _ in range(50):
        r = refs.new_payment_reference()
        assert refs.is_well_formed(r)
    assert not refs.is_well_formed("GOV-26-ABCDEF-X")


def test_unit_03_xml_settlement_roundtrip_and_xsd():
    txns = [{"txn_id": "T1", "reference": "GOV-26-ABCDEF-1", "receipt_no": "R1", "branch": "MZ", "method": "CASH", "amount": 30.0, "paid_at": "2026-11-29T10:00:00Z"}]
    xml = build_settlement("2026-11-29", "2026-11-29T18:00:00Z", txns)
    p = parse_settlement(xml)
    assert p["count"] == 1 and p["total"] == 30.0 and p["transactions"][0]["reference"] == "GOV-26-ABCDEF-1"


def test_unit_04_xsd_rejects_bad_method_and_malformed():
    xml = build_settlement("2026-11-29", "x", [{"txn_id": "T1", "reference": "GOV-26-ABCDEF-1", "receipt_no": "R1", "branch": "MZ", "method": "CASH", "amount": 30.0, "paid_at": "x"}])
    for bad in (xml.replace(b">CASH<", b">BITCOIN<"), b"<not-closed>"):
        try:
            parse_settlement(bad)
            assert False, "should fail"
        except SettlementError:
            pass


def test_unit_05_xxe_entities_not_resolved():
    evil = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><x>&e;</x>'
    try:
        parse_settlement(evil)
        assert False
    except SettlementError as e:
        assert "root:x" not in str(e)


# ---------------- access control
def test_sec_01_counter_requires_login(client):
    assert client.get("/eptc/api/v1/transactions").status_code == 401


def test_sec_02_wrong_role_forbidden(client, gov_officer, cashier):
    # a ministry token cannot be used at EPTC, a cashier cannot approve applications
    assert client.get("/eptc/api/v1/transactions", headers=gov_officer).status_code == 403
    assert client.get("/gov/api/v1/service-requests", headers=cashier).status_code == 403


def test_sec_03_bad_password(client):
    assert client.post("/gov/api/v1/auth/login", json={"username": "gov.officer", "password": "x"}).status_code == 401


def test_sec_04_unsigned_org_call_rejected(client):
    ref = apply(client)["reference"]
    assert client.get(f"/gov/api/v1/payment-requests/{ref}").status_code == 403


def test_sec_05_tampered_body_rejected(client):
    body = json.dumps({"topic": "payment.recorded", "data": {"reference": "X"}}).encode()
    h = sign_request("EPTC", "POST", "/api/v1/events/payment-recorded", body)
    tampered = body.replace(b"X", b"Y")
    r = client.post("/gov/api/v1/events/payment-recorded", content=tampered, headers={**h, "Content-Type": "application/json"})
    assert r.status_code == 401 and "Signature" in r.json()["detail"]


def test_sec_06_org_not_allowed_on_endpoint(client):
    body = json.dumps({"topic": "x", "data": {}}).encode()
    h = sign_request("ERS", "POST", "/api/v1/events/payment-recorded", body)  # only EPTC may send this
    assert client.post("/gov/api/v1/events/payment-recorded", content=body, headers={**h, "Content-Type": "application/json"}).status_code == 403


def test_sec_07_replayed_old_request_rejected(client):
    ref = apply(client)["reference"]
    h = sign_request("EPTC", "GET", f"/api/v1/payment-requests/{ref}", b"")
    h["X-Timestamp"] = str(int(time.time()) - 3600)
    assert client.get(f"/gov/api/v1/payment-requests/{ref}", headers=h).status_code == 401


def test_sec_08_audit_chain_valid_and_detects_tampering(client):
    from .conftest import login
    admin = login(client, "gov", "gov.admin")
    v = client.get("/gov/api/v1/audit", headers=admin).json()["verification"]
    assert v["valid"] is True and v["entries"] > 0
    from app.government.api import db
    db.run("UPDATE audit_log SET detail='{\"amount\": 1}' WHERE id=1")
    v2 = client.get("/gov/api/v1/audit", headers=admin).json()["verification"]
    assert v2["valid"] is False and v2["broken_at_id"] == 1


# ---------------- SOAP
ENV = """<?xml version="1.0"?><soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/" xmlns:rcs="urn:eswatini:ers:revenue:1.0">
<soap:Header><rcs:ApiKey>{key}</rcs:ApiKey></soap:Header><soap:Body>{body}</soap:Body></soap:Envelope>"""


def test_soap_01_wsdl_served(client):
    r = client.get("/ers/soap?wsdl")
    assert r.status_code == 200 and "ErsRevenueService" in r.text and "/ers/soap" in r.text


def test_soap_02_get_revenue_summary(client):
    body = "<rcs:GetRevenueSummary><rcs:FromDate>2026-01-01</rcs:FromDate><rcs:ToDate>2030-12-31</rcs:ToDate></rcs:GetRevenueSummary>"
    r = client.post("/ers/soap", content=ENV.format(key="gov-demo-key", body=body), headers={"Content-Type": "text/xml"})
    assert r.status_code == 200 and "TotalCollected" in r.text


def test_soap_03_fault_without_key(client):
    body = "<rcs:GetPaymentStatus><rcs:Reference>X</rcs:Reference></rcs:GetPaymentStatus>"
    r = client.post("/ers/soap", content=ENV.format(key="nope", body=body), headers={"Content-Type": "text/xml"})
    assert r.status_code == 401 and "faultcode" in r.text


# ---------------- middleware
def test_mom_01_failed_delivery_kept_and_retried(client):
    """Point-to-point/outbox: a message to an unreachable consumer stays PENDING, then is delivered on retry."""
    import asyncio
    from app.government.api import ctx

    calls = []

    async def flaky(msg):
        calls.append(msg)
        if len(calls) == 1:
            raise RuntimeError("SMS gateway down")

    ctx.broker.register_consumer("test.queue", flaky)
    first = asyncio.run(ctx.broker.send_to_queue("test.queue", {"n": 1}))
    assert first["status"] == "PENDING"
    asyncio.run(ctx.broker.retry_pending())
    row = ctx.db.one("SELECT status, attempts FROM outbox WHERE id=?", (first["id"],))
    assert row["status"] == "DELIVERED" and row["attempts"] == 2


def test_api_01_versioned_health(client):
    for org in ("gov", "eptc", "ers"):
        h = client.get(f"/{org}/api/v1/health").json()
        assert h["status"] == "UP" and h["api"] == "v1"
