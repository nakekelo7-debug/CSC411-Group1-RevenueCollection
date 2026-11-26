# 8–10-minute presentation narration guide

**00:00–00:50** Introduce the group, title and three proposed institutional roles. Explain the workflow is an academic simulation.

**00:50–01:40** Explain the problem of disconnected records, delays, reconciliation errors and the integration objective.

**01:40–02:30** Describe citizens, Government, EPTC and ERS and walk through the DFD.

**02:30–03:20** Explain Spring Boot REST architecture, JSON, endpoints, JPA and H2 demo storage.

**03:20–04:20** Open http://localhost:8080. Create a Government service request; point out generated reference, amount and PENDING status.

**04:20–05:20** Enter reference in EPTC module and record exact payment; explain receipt and PAID status.

**05:20–06:10** Reconcile through ERS; explain RECONCILED status and audit event.

**06:10–07:00** Check Government status and audit trail; discuss shared reference and traceability.

**07:00–07:50** Show one validation case (duplicate payment or wrong amount) and HTTP 409/400.

**07:50–08:40** Explain security and scope limits: simulated roles, no real settlement, production needs TLS and authorization.

**08:40–09:20** Summarize benefits, limitations, future work and invite questions.

Record actual screen demonstration and group narration to MP4; this text is not a video file.
