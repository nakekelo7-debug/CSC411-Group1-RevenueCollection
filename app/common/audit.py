"""Tamper-evident audit trail (hash chain).

Every important action is appended to an audit table. Each row stores the
SHA-256 hash of its own content plus the previous row's hash, so editing or
deleting an old row breaks the chain and `verify()` reports where.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from .db import Database

AUDIT_SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at TEXT NOT NULL,
  actor TEXT NOT NULL,
  action TEXT NOT NULL,
  subject TEXT NOT NULL,
  detail TEXT NOT NULL,
  prev_hash TEXT NOT NULL,
  hash TEXT NOT NULL
);
"""

GENESIS = "0" * 64


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class AuditLog:
    def __init__(self, db: Database):
        self.db = db

    @staticmethod
    def _hash(prev: str, at: str, actor: str, action: str, subject: str, detail: str) -> str:
        return hashlib.sha256("|".join([prev, at, actor, action, subject, detail]).encode()).hexdigest()

    def record(self, actor: str, action: str, subject: str, detail: dict | None = None) -> None:
        detail_s = json.dumps(detail or {}, sort_keys=True)
        with self.db.tx() as c:
            row = c.execute("SELECT hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
            prev = row[0] if row else GENESIS
            at = now_iso()
            h = self._hash(prev, at, actor, action, subject, detail_s)
            c.execute(
                "INSERT INTO audit_log(at,actor,action,subject,detail,prev_hash,hash) VALUES(?,?,?,?,?,?,?)",
                (at, actor, action, subject, detail_s, prev, h),
            )

    def entries(self, limit: int = 100) -> list[dict]:
        rows = self.db.all("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,))
        for r in rows:
            r["detail"] = json.loads(r["detail"])
        return rows

    def verify(self) -> dict:
        prev = GENESIS
        rows = self.db.all("SELECT * FROM audit_log ORDER BY id")
        for r in rows:
            expected = self._hash(prev, r["at"], r["actor"], r["action"], r["subject"], r["detail"])
            if r["prev_hash"] != prev or r["hash"] != expected:
                return {"valid": False, "entries": len(rows), "broken_at_id": r["id"]}
            prev = r["hash"]
        return {"valid": True, "entries": len(rows), "head": prev}
