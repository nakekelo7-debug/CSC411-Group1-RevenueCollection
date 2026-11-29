"""End-to-end tests of the inter-organisational process (DFD steps 1-6)."""
from app.eptc.api import business_date

from .conftest import apply, pay


def test_e2e_01_catalogue_lists_services_with_fees(client):
    s = client.get("/gov/api/v1/services").json()
    assert len(s) >= 14
    assert all(x["fee"] > 0 and x["ministry"] for x in s)


def test_e2e_02_full_happy_path(client, cashier, supervisor, ers_officer, gov_officer):
    a = apply(client, "MVL")
    ref = a["reference"]
    assert a["status"] == "PENDING_PAYMENT" and a["amount"] == 450

    look = client.get(f"/eptc/api/v1/references/{ref}", headers=cashier).json()
    assert look["payable"] is True and look["amount"] == 450

    p = pay(client, {**cashier, "Idempotency-Key": "e2e-02"}, ref, 450, tendered=500)
    assert p.status_code == 201, p.text
    body = p.json()
    assert body["change_given"] == 50
    assert {d["target"]: d["status"] for d in body["deliveries"]} == {"GOV": "DELIVERED", "ERS": "DELIVERED"}

    # ERS verified immediately (step 4) and told the ministry
    col = [c for c in client.get("/ers/api/v1/collections", headers=ers_officer).json() if c["reference"] == ref][0]
    assert col["status"] == "VERIFIED" and all(c["passed"] for c in col["checks"])
    assert client.get(f"/gov/api/v1/service-requests/{ref}/track").json()["status"] == "PAYMENT_VERIFIED"

    # ministry processes (step 5)
    r = client.post(f"/gov/api/v1/service-requests/{ref}/approve", headers=gov_officer, json={"note": "ok"})
    assert r.status_code == 200 and r.json()["status"] == "APPROVED"
    assert client.post(f"/gov/api/v1/service-requests/{ref}/complete", headers=gov_officer).json()["status"] == "COMPLETED"

    # end of day XML settlement reconciles (step 6)
    s = client.post(f"/eptc/api/v1/settlements/{business_date()}/submit", headers=supervisor, json={}).json()
    assert s["status"] == "MATCHED", s
    col = [c for c in client.get("/ers/api/v1/collections", headers=ers_officer).json() if c["reference"] == ref][0]
    assert col["status"] == "RECONCILED"
    assert client.get(f"/gov/api/v1/service-requests/{ref}/track").json()["reconciled"] is True
    tx = client.get("/eptc/api/v1/transactions", headers=cashier).json()["transactions"]
    assert [t for t in tx if t["reference"] == ref][0]["settlement_status"] == "SETTLED"

    # revenue report to Ministry of Finance
    from .conftest import login
    mof = login(client, "ers", "mof.analyst")
    rep = client.get(f"/ers/api/v1/reports/revenue?from={business_date()}&to={business_date()}", headers=mof).json()
    assert rep["total_reconciled"] >= 450
    assert any(h["revenue_head"] == "Motor Vehicle Fees" for h in rep["by_revenue_head"])


def test_e2e_03_duplicate_payment_is_409(client, cashier):
    ref = apply(client)["reference"]
    assert pay(client, cashier, ref, 350).status_code == 201
    r = pay(client, cashier, ref, 350)
    assert r.status_code == 409 and "Duplicate" in r.json()["detail"]


def test_e2e_04_idempotency_key_replays_same_receipt(client, cashier):
    ref = apply(client)["reference"]
    h = {**cashier, "Idempotency-Key": "same-click"}
    r1 = pay(client, h, ref, 350).json()
    r2 = pay(client, h, ref, 350).json()
    assert r1["receipt_no"] == r2["receipt_no"] and r2["replayed"] is True


def test_e2e_05_unknown_reference_is_404(client, cashier):
    from app.common.refs import check_digit
    body = "GOV-26-ZZZZZZ"
    r = client.get(f"/eptc/api/v1/references/{body}-{check_digit(body)}", headers=cashier)
    assert r.status_code == 404


def test_e2e_06_mistyped_reference_caught_by_check_digit(client, cashier):
    ref = apply(client)["reference"]
    bad = ref[:-1] + str((int(ref[-1]) + 1) % 10)
    assert client.get(f"/eptc/api/v1/references/{bad}", headers=cashier).status_code == 422


def test_e2e_07_wrong_amount_rejected(client, cashier):
    ref = apply(client)["reference"]
    r = pay(client, cashier, ref, 300)
    assert r.status_code == 422 and "exactly" in r.json()["detail"]


def test_e2e_08_card_decline_and_momo(client, cashier):
    ref = apply(client)["reference"]
    assert pay(client, cashier, ref, 350, "CARD", card_last4="0000").status_code == 402
    assert pay(client, cashier, ref, 350, "MOMO", momo_number="76123456").status_code == 201


def test_e2e_09_ministry_cannot_approve_before_ers_verifies(client, gov_officer):
    ref = apply(client)["reference"]
    r = client.post(f"/gov/api/v1/service-requests/{ref}/approve", headers=gov_officer, json={})
    assert r.status_code == 409


def test_e2e_10_cancelled_reference_cannot_be_paid(client, cashier, gov_officer):
    ref = apply(client)["reference"]
    assert client.post(f"/gov/api/v1/service-requests/{ref}/cancel", headers=gov_officer).status_code == 200
    assert pay(client, cashier, ref, 350).status_code == 409


def test_e2e_11_forged_notice_becomes_exception(client):
    from .conftest import login
    admin = login(client, "ers", "ers.admin")
    ref = apply(client)["reference"]
    r = client.post("/ers/api/v1/admin/inject-faulty-notice", headers=admin, json={"reference": ref, "amount": 999}).json()
    assert r["status"] == "EXCEPTION"
    assert client.get(f"/gov/api/v1/service-requests/{ref}/track").json()["status"] == "PENDING_PAYMENT"


def test_e2e_12_tampered_settlement_shows_discrepancy(client, cashier, supervisor):
    ref = apply(client, "BMD")["reference"]
    assert pay(client, cashier, ref, 50).status_code == 201
    xml = client.get(f"/eptc/api/v1/settlements/{business_date()}.xml", headers=supervisor).text
    tampered = xml.replace(">50.00<", ">40.00<", 1)
    s = client.post(f"/eptc/api/v1/settlements/{business_date()}/submit", headers=supervisor, json={"xml": tampered}).json()
    assert s["status"] == "DISCREPANCY"
    assert any(d["rule"] in ("R2", "R3") for d in s["discrepancies"])


def test_e2e_13_citizen_received_sms_via_queue(client, gov_officer):
    apply(client)
    d = client.get("/gov/api/v1/dashboard", headers=gov_officer).json()
    assert any("Pay E" in m["message"] for m in d["recent_sms"])
