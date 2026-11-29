# Integrated Government Revenue Collection System
### Government of Eswatini · EPTC (Post Office) · Eswatini Revenue Service (ERS)

**CSC411 Integrative Programming Technologies — Mini Project 2026 — Group 1**
University of Eswatini, Department of Computer Science

> Academic prototype. Payments are simulated and fees are illustrative, not official tariffs.

**Live demo:** _see the link in the repository's About panel_ · Demo password for every account: `Demo@2026`

---

## The process being automated

Citizens pay for government services (motor vehicle licences, passports, IDs, BMD certificates, trading licences, …) at the Manzini and Mbabane post offices. Three organisations must work together:

| DFD step | What happens | Organisation | System |
|---|---|---|---|
| 1 | Citizen applies for a government service | Relevant ministry | Government API |
| 2 | Ministry determines the applicable fee and issues a payment reference | Relevant ministry | Government API |
| 3 | Citizen pays at a post-office counter (cash, card or MoMo) and gets a receipt | EPTC | EPTC API |
| 4 | ERS records the payment and verifies it with the ministry and EPTC | ERS | ERS API |
| 5 | Ministry sees the verified payment and processes the application | Relevant ministry | Government API |
| 6 | ERS reconciles EPTC's daily XML settlement and reports revenue to the Ministry of Finance | ERS | ERS API (REST + SOAP) |

## Architecture

```
            Browser portal (HTML/CSS/JavaScript, fetch + JSON)
                 │            │             │
   ┌─────────────▼──┐  ┌──────▼───────┐  ┌──▼──────────────┐
   │ Government API │  │   EPTC API   │  │    ERS API      │
   │  /gov/api/v1   │◄─►  /eptc/api/v1 ◄─►  /ers/api/v1     │◄── SOAP 1.1 /ers/soap (WSDL)
   │ government.db  │  │   eptc.db    │  │    ers.db       │
   └────────────────┘  └──────────────┘  └─────────────────┘
        signed REST calls (API key + HMAC-SHA256) and a message outbox
        (publish/subscribe topics + point-to-point queues)
```

* **Three independent services**, one per organisation, each with its **own database**. No organisation reads another's tables; data only crosses over REST.
* **Organisation-to-organisation security:** every call carries `X-Org-Id`, `X-Api-Key`, `X-Timestamp`, `X-Signature` (HMAC-SHA256 over method, path, time and body). Tampered, replayed or unauthorised calls are rejected.
* **Staff security:** PBKDF2 password hashes, JWT bearer tokens, role-based access (cashier, supervisor, ministry officer, ERS officer, Treasury analyst, admin).
* **Message-oriented middleware:** EPTC *publishes* `payment.recorded`; Government and ERS *subscribe*. ERS publishes `payment.verified` and `reconciliation.completed`. Citizen SMS go through a *point-to-point queue*. All messages go through a transactional **outbox** and are retried if a receiver is down.
* **XML data exchange:** EPTC's end-of-day settlement is an XML file validated against [`schemas/settlement.xsd`](schemas/settlement.xsd) (XXE-safe parser).
* **SOAP web service:** ERS exposes `GetPaymentStatus` and `GetRevenueSummary`, described by [`schemas/ers-revenue.wsdl`](schemas/ers-revenue.wsdl).
* **Socket programming:** [`scripts/receipt_printer.py`](scripts/receipt_printer.py) is a multi-client TCP receipt printer (port 9100) that EPTC prints to when `RECEIPT_PRINTER` is set.
* **Tamper-evident audit trail:** each organisation's audit log is a SHA-256 hash chain.

### Design patterns used

| Pattern | Type | Where |
|---|---|---|
| Singleton | Creational | `common/config.py` – one Settings object per process |
| Factory Method | Creational | `common/refs.py` – payment references with check digit; `org_app.build_org_app` |
| Adapter / Proxy | Structural | `common/peer.py` – PeerClient hides HTTP, signing, retries |
| Facade | Structural | `app/main.py` – one entry point over three APIs |
| Repository | Structural (data) | `government/api.py` `RequestRepository` |
| Strategy | Behavioural | `eptc/payment_methods.py` – Cash / Card / MoMo |
| Observer (Pub/Sub) | Behavioural | `common/broker.py` – topics and subscribers |
| Template Method | Behavioural | `common/org_app.py` – shared skeleton for each organisation |

## Run it locally

```bash
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
RCS_PEER_BASE_URL=http://127.0.0.1:8000 uvicorn app.main:app --port 8000
# Windows PowerShell:  $env:RCS_PEER_BASE_URL="http://127.0.0.1:8000"; uvicorn app.main:app --port 8000
```

Open http://127.0.0.1:8000. API docs: `/gov/docs`, `/eptc/docs`, `/ers/docs`. WSDL: `/ers/soap?wsdl`.

**Three separate servers** (closer to real life): `docker compose up --build` → Government :8001, EPTC :8002, ERS :8003.

**Tests:** `pip install pytest && pytest -v` (31 tests: unit, security, XML/SOAP, middleware, end-to-end).

**Postman:** import `postman/CSC411-Revenue-Collection.postman_collection.json` and run the folders in order.

## Demo accounts (password `Demo@2026`)

| Organisation | Username | Role |
|---|---|---|
| EPTC | `eptc.manzini`, `eptc.mbabane` | Counter cashier |
| EPTC | `eptc.supervisor` | Supervisor (sends settlement XML) |
| Government | `gov.officer` | Ministry officer |
| ERS | `ers.officer` | Revenue accounting |
| ERS | `mof.analyst` | Ministry of Finance (Treasury) |
| each | `gov.admin`, `eptc.admin`, `ers.admin` | IT administrator |

## Main REST endpoints (v1)

| Method | Path | Who |
|---|---|---|
| GET | `/gov/api/v1/services` | public |
| POST | `/gov/api/v1/service-requests` | citizen |
| GET | `/gov/api/v1/service-requests/{ref}/track` | public |
| GET | `/gov/api/v1/payment-requests/{ref}` | EPTC, ERS (signed) |
| POST | `/gov/api/v1/service-requests/{ref}/approve` · `/reject` · `/complete` | ministry officer |
| GET | `/eptc/api/v1/references/{ref}` | cashier |
| POST | `/eptc/api/v1/payments` (`Idempotency-Key` header) | cashier |
| GET | `/eptc/api/v1/receipts/{no}/verify` | public |
| GET | `/eptc/api/v1/settlements/{date}.xml` | supervisor |
| POST | `/eptc/api/v1/settlements/{date}/submit` | supervisor |
| POST | `/ers/api/v1/collections` | EPTC (signed, via broker) |
| POST | `/ers/api/v1/settlements` (XML body) | EPTC (signed) |
| GET | `/ers/api/v1/reports/revenue?from=&to=` | ERS officer, Treasury |
| POST | `/ers/soap` | SOAP clients |

Error codes: `401` not signed in / bad signature · `403` wrong role or organisation · `404` unknown reference · `409` duplicate payment or wrong state · `422` invalid input or mistyped reference · `402` payment declined.

## Repository layout

```
app/common      config, db, security, audit, broker, peer client, XML helpers
app/government  ministry service catalogue, applications, processing
app/eptc        counter payments, payment strategies, receipts, settlement XML
app/ers         verification, reconciliation, revenue reports, SOAP
web/            portal (HTML, CSS, JavaScript)
schemas/        settlement.xsd, ers-revenue.wsdl
tests/          pytest suite
scripts/        receipt_printer.py (TCP), ui_walkthrough.py (browser test + screenshots)
docs/           diagrams and screenshots
```

## Group members

| Name | Student no. |
|---|---|
| Dlamini Sabelo Nakekelo | 148593 |
| Dlamini Mcabango Khayelihle | 202304774 |
| Mlipha Wonderboy | 202304669 |
| Nsibande Sabelo | 202103327 |
| Shabalala Nandiso | 202101623 |
| Cebe Mcebo Glen | 202004824 |
