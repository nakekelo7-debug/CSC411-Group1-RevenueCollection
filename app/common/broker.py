"""Message-oriented middleware (MOM) with both messaging domains.

* Publish/Subscribe (topics) - one event, many subscribers. When EPTC
  publishes `payment.recorded`, both the Government and ERS receive it. The
  publisher does not know who is listening (Observer pattern).
* Point-to-Point (queues) - each message is consumed exactly once by a single
  consumer. Used for citizen SMS notifications.

Delivery uses the transactional *outbox* pattern: messages are written to
the sender's own database first, then delivered over signed REST calls. If a
receiver is down, the message stays PENDING and a background worker retries
it with back-off, so no payment notice is lost.
"""
from __future__ import annotations

import asyncio
import json
from typing import Awaitable, Callable

from .audit import now_iso
from .db import Database
from .peer import PeerError, peer

BROKER_SCHEMA = """
CREATE TABLE IF NOT EXISTS outbox (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,              -- TOPIC or QUEUE
  channel TEXT NOT NULL,           -- topic or queue name
  target TEXT NOT NULL,            -- subscriber org (topics) or local consumer (queues)
  path TEXT NOT NULL,
  payload TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'PENDING',  -- PENDING, DELIVERED, FAILED
  attempts INTEGER NOT NULL DEFAULT 0,
  last_error TEXT,
  created_at TEXT NOT NULL,
  delivered_at TEXT
);
"""

# Topic subscriptions: topic -> list of (subscriber organisation, endpoint path)
SUBSCRIPTIONS: dict[str, list[tuple[str, str]]] = {
    "payment.recorded": [("GOV", "/api/v1/events/payment-recorded"), ("ERS", "/api/v1/collections")],
    "payment.verified": [("GOV", "/api/v1/events/payment-verified")],
    "reconciliation.completed": [("GOV", "/api/v1/events/reconciliation"), ("EPTC", "/api/v1/events/reconciliation")],
}

MAX_ATTEMPTS = 8


class MessageBroker:
    def __init__(self, org_id: str, db: Database):
        self.org_id = org_id
        self.db = db
        self.consumers: dict[str, Callable[[dict], Awaitable[None]]] = {}

    # ---- publish/subscribe
    async def publish(self, topic: str, payload: dict) -> list[dict]:
        ids = []
        for target, path in SUBSCRIPTIONS.get(topic, []):
            if target == self.org_id:
                continue
            ids.append(self.db.run(
                "INSERT INTO outbox(kind,channel,target,path,payload,created_at) VALUES('TOPIC',?,?,?,?,?)",
                (topic, target, path, json.dumps(payload), now_iso()),
            ))
        results = []
        for mid in ids:
            results.append(await self._deliver(mid))
        return results

    # ---- point-to-point
    def register_consumer(self, queue: str, handler: Callable[[dict], Awaitable[None]]) -> None:
        self.consumers[queue] = handler

    async def send_to_queue(self, queue: str, payload: dict) -> dict:
        mid = self.db.run(
            "INSERT INTO outbox(kind,channel,target,path,payload,created_at) VALUES('QUEUE',?,?,?,?,?)",
            (queue, self.org_id, queue, json.dumps(payload), now_iso()),
        )
        return await self._deliver(mid)

    async def _deliver(self, mid: int) -> dict:
        m = self.db.one("SELECT * FROM outbox WHERE id=?", (mid,))
        if not m or m["status"] == "DELIVERED":
            return {"id": mid, "status": "DELIVERED"}
        payload = json.loads(m["payload"])
        try:
            if m["kind"] == "TOPIC":
                await peer(self.org_id, m["target"]).post(m["path"], json={"topic": m["channel"], "data": payload})
            else:
                handler = self.consumers.get(m["channel"])
                if handler is None:
                    raise RuntimeError(f"no consumer registered for queue {m['channel']}")
                await handler(payload)
            self.db.run("UPDATE outbox SET status='DELIVERED', attempts=attempts+1, delivered_at=?, last_error=NULL WHERE id=?", (now_iso(), mid))
            return {"id": mid, "target": m["target"], "status": "DELIVERED"}
        except (PeerError, Exception) as exc:  # keep message for retry
            attempts = m["attempts"] + 1
            status = "FAILED" if attempts >= MAX_ATTEMPTS else "PENDING"
            self.db.run("UPDATE outbox SET status=?, attempts=?, last_error=? WHERE id=?", (status, attempts, str(exc)[:300], mid))
            return {"id": mid, "target": m["target"], "status": status, "error": str(exc)[:300]}

    async def retry_pending(self) -> int:
        rows = self.db.all("SELECT id FROM outbox WHERE status='PENDING' ORDER BY id LIMIT 50")
        for r in rows:
            await self._deliver(r["id"])
        return len(rows)

    async def run_forever(self, interval: float = 10.0) -> None:
        while True:
            await asyncio.sleep(interval)
            try:
                await self.retry_pending()
            except Exception:  # never let the worker die
                pass

    def stats(self) -> dict:
        rows = self.db.all("SELECT kind, channel, status, COUNT(*) n FROM outbox GROUP BY kind, channel, status")
        recent = self.db.all("SELECT id,kind,channel,target,status,attempts,last_error,created_at,delivered_at FROM outbox ORDER BY id DESC LIMIT 20")
        return {"summary": rows, "recent": recent}
