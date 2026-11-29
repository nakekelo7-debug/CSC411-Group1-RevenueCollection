"""Template for an organisation's API (Template Method / Factory).

Government, EPTC and ERS each call `build_org_app()` to get a FastAPI app with
the same cross-cutting features: versioned routes, staff login, health check,
audit trail endpoints, broker statistics and consistent error responses.
Each organisation then adds its own business routes.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, FastAPI, HTTPException
from pydantic import BaseModel

from .audit import AUDIT_SCHEMA, AuditLog
from .broker import BROKER_SCHEMA, MessageBroker
from .config import API_VERSION, APP_VERSION, get_settings
from .db import Database
from .security import hash_password, issue_token, require_roles, verify_password

USERS_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  username TEXT PRIMARY KEY,
  display_name TEXT NOT NULL,
  role TEXT NOT NULL,
  branch TEXT,
  password_hash TEXT NOT NULL
);
"""

DEMO_PASSWORD = "Demo@2026"


class LoginIn(BaseModel):
    username: str
    password: str


class OrgContext:
    def __init__(self, org_id: str, name: str, schema: str, demo_users: list[tuple[str, str, str, str | None]]):
        s = get_settings()
        self.org_id = org_id
        self.name = name
        self.db = Database(s.data_dir / f"{org_id.lower()}.db", AUDIT_SCHEMA + BROKER_SCHEMA + USERS_SCHEMA + schema)
        self.audit = AuditLog(self.db)
        self.broker = MessageBroker(org_id, self.db)
        for username, display, role, branch in demo_users:
            if not self.db.one("SELECT 1 FROM users WHERE username=?", (username,)):
                self.db.run(
                    "INSERT INTO users(username,display_name,role,branch,password_hash) VALUES(?,?,?,?,?)",
                    (username, display, role, branch, hash_password(DEMO_PASSWORD)),
                )


def build_org_app(ctx: OrgContext, description: str) -> tuple[FastAPI, APIRouter]:
    app = FastAPI(
        title=f"{ctx.name} API",
        version=APP_VERSION,
        description=description,
        docs_url="/docs",
        openapi_url="/openapi.json",
    )
    api = APIRouter(prefix=f"/api/{API_VERSION}")

    @api.get("/health", tags=["system"])
    def health():
        return {"org": ctx.org_id, "name": ctx.name, "status": "UP", "version": APP_VERSION, "api": API_VERSION}

    @api.post("/auth/login", tags=["auth"])
    def login(body: LoginIn):
        u = ctx.db.one("SELECT * FROM users WHERE username=?", (body.username.strip().lower(),))
        if not u or not verify_password(body.password, u["password_hash"]):
            ctx.audit.record(body.username, "LOGIN_FAILED", "auth", {})
            raise HTTPException(status_code=401, detail="Wrong username or password")
        ctx.audit.record(u["username"], "LOGIN", "auth", {"role": u["role"]})
        token = issue_token(u["username"], u["role"], ctx.org_id, u["display_name"])
        return {"access_token": token, "token_type": "bearer", "user": {k: u[k] for k in ("username", "display_name", "role", "branch")}, "org": ctx.org_id}

    @api.get("/audit", tags=["system"])
    def audit(limit: int = 100, _user=Depends(require_roles("admin", "gov_officer", "eptc_supervisor", "ers_officer"))):
        return {"verification": ctx.audit.verify(), "entries": ctx.audit.entries(limit)}

    @api.get("/messages", tags=["system"])
    def messages(_user=Depends(require_roles("admin", "gov_officer", "eptc_supervisor", "ers_officer"))):
        return ctx.broker.stats()

    @api.post("/messages/retry", tags=["system"])
    async def retry(_user=Depends(require_roles("admin"))):
        return {"retried": await ctx.broker.retry_pending()}

    return app, api
