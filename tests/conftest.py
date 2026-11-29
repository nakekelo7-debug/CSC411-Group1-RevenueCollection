import os
import tempfile

import pytest

os.environ["RCS_DATA_DIR"] = tempfile.mkdtemp(prefix="rcs-test-")
os.environ["RCS_PEER_BASE_URL"] = "inprocess"

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

PW = "Demo@2026"


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


def login(client, org, user):
    r = client.post(f"/{org}/api/v1/auth/login", json={"username": user, "password": PW})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["access_token"]}


@pytest.fixture(scope="session")
def cashier(client):
    return login(client, "eptc", "eptc.manzini")


@pytest.fixture(scope="session")
def supervisor(client):
    return login(client, "eptc", "eptc.supervisor")


@pytest.fixture(scope="session")
def ers_officer(client):
    return login(client, "ers", "ers.officer")


@pytest.fixture(scope="session")
def gov_officer(client):
    return login(client, "gov", "gov.officer")


def apply(client, code="PAS", name="Sipho Dlamini"):
    r = client.post("/gov/api/v1/service-requests", json={
        "service_code": code, "payer_name": name, "payer_id_number": "9001015800123", "payer_phone": "76123456"})
    assert r.status_code == 201, r.text
    return r.json()


def pay(client, headers, ref, amount, method="CASH", **extra):
    return client.post("/eptc/api/v1/payments", headers=headers, json={"reference": ref, "method": method, "amount": amount, **extra})
