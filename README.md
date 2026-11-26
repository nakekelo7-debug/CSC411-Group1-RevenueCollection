# CSC 411 Group 1 – Integrated Revenue Collection System

Academic simulation of Eswatini Government, EPTC post office payment collection and ERS reconciliation. **Not connected to actual government systems; no real payments.**

## Requirements
Java 21 JDK; Maven 3.9+; IntelliJ IDEA Community Edition or VS Code with Java extensions; internet access for first Maven dependency download.

## Run
1. Extract ZIP, open project folder in IntelliJ IDEA, choose **Open as Maven Project**.
2. Wait for Maven to download dependencies.
3. Run `RevenueApplication.java` or terminal: `mvn spring-boot:run`.
4. Open http://localhost:8080/.
5. Government: enter a name and select service, create reference. EPTC: pay exact fee. ERS: reconcile. Government: check status. Inspect audit trail.

## API routes
- `GET /api/government/services`
- `POST /api/government/requests` body `{"citizenName":"Demo Citizen","service":"Birth Certificate"}`
- `GET /api/government/requests`
- `GET /api/government/requests/{reference}`
- `POST /api/eptc/payments/{reference}` body `{"amount":50.00}`
- `POST /api/ers/reconcile/{reference}`
- `GET /api/audit/{reference}`

## Database
Persistent embedded H2 database under `./data/`. For production, use separate institutional databases and authenticated APIs; this single application is a simulated multi-organization proof of concept. MySQL can replace H2 in a later phase.

## Tests
`mvn test` (requires Maven and internet for dependencies). Check duplicate payments, incorrect amounts, invalid references, premature reconciliation.

## GitHub
Each group member creates a GitHub account. Create a private/public repository as directed, commit project files (exclude `data/`, `target/`, `.idea/`), and include repository and profile links in final submission.

## Group members
Dlamini Sabelo Nakekelo (148593); Mlipha Wonderboy (number pending); Dlamini (full name/number pending); Nsibande Sabelo (number pending); Tshabalala Nandiso (number pending).

## Disclaimer
Demo fees are invented illustrative values, not official government tariffs. Roles and ERS reconciliation participation are proposed academic assumptions, not verified institutional practices. Authentication, TLS, distributed transactions and financial settlement are outside this prototype.
