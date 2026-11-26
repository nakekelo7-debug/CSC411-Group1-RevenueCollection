# System diagrams (Mermaid)

## Context diagram
```mermaid
flowchart LR
 Citizen[Citizen] -->|Service request| SYS((0 Integrated Revenue System))
 GOV[Government Officer] -->|Request and enquiry| SYS
 SYS -->|Reference / status| GOV
 EPTC[EPTC Cashier] -->|Payment amount and reference| SYS
 SYS -->|Amount due / receipt| EPTC
 ERS[ERS Officer] -->|Reconciliation instruction| SYS
 SYS -->|Reconciliation result| ERS
 SYS -->|Reference / receipt| Citizen
```

## Level 1 DFD
```mermaid
flowchart TD
 G[Government] -->|Citizen and service| P1((1.0 Create Request))
 P1 -->|Reference and amount| D1[(D1 Payment Requests)]
 E[EPTC] -->|Reference| P2((2.0 Lookup Fee))
 D1 --> P2
 P2 -->|Amount due| E
 E -->|Payment| P3((3.0 Record Payment))
 P3 --> D1
 P3 --> D2[(D2 Audit Events)]
 R[ERS] -->|Reconcile reference| P4((4.0 Reconcile))
 D1 --> P4
 P4 --> D1
 P4 --> D2
 D1 --> P5((5.0 Status and Receipt))
 P5 --> G
 P5 --> E
```

## Component architecture
```mermaid
flowchart TD
 UI[Browser HTML JavaScript] -->|HTTP JSON| API[Spring Boot REST API]
 API --> GOV[Government routes]
 API --> EPTC[EPTC routes]
 API --> ERS[ERS routes]
 GOV --> JPA[Spring Data JPA]
 EPTC --> JPA
 ERS --> JPA
 JPA --> DB[(H2 demo database)]
```

## Class diagram
```mermaid
classDiagram
 class RevenueController {+create(NewRequest) PaymentRequest;+pay(String,PayRequest) PaymentRequest;+reconcile(String) PaymentRequest;+get(String) PaymentRequest}
 class PaymentRequest {+Long id;+String reference;+String citizenName;+String service;+BigDecimal amount;+String status;+Instant paidAt;+Instant reconciledAt;+String receiptNumber}
 class AuditEvent {+Long id;+String reference;+String organization;+String action;+Instant createdAt}
 class PaymentRepository {+findByReference(String)}
 class AuditRepository {+findByReferenceOrderByCreatedAtAsc(String)}
 RevenueController --> PaymentRepository
 RevenueController --> AuditRepository
 PaymentRepository --> PaymentRequest
 AuditRepository --> AuditEvent
```

## Sequence diagram
```mermaid
sequenceDiagram
 participant G as Government
 participant API as Spring Boot API
 participant E as EPTC
 participant R as ERS
 G->>API: POST /government/requests
 API-->>G: 201 reference PENDING
 E->>API: GET /government/requests/{ref}
 API-->>E: amount due
 E->>API: POST /eptc/payments/{ref}
 API-->>E: 200 PAID receipt
 R->>API: POST /ers/reconcile/{ref}
 API-->>R: 200 RECONCILED
 G->>API: GET /government/requests/{ref}
 API-->>G: RECONCILED
```
