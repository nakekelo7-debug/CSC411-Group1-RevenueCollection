"""Security building blocks shared by the three organisations.

* Staff authentication  - PBKDF2-SHA256 password hashes + short-lived JWTs.
* Role-based access     - each endpoint lists the roles allowed to call it
                           (Least Privilege, Complete Mediation).
* Organisation-to-organisation trust - every REST call between Government,
  EPTC and ERS carries an API key and an HMAC-SHA256 signature over the
  method, path, timestamp and body. A tampered or replayed message is rejected
  (integrity + authenticity), and each endpoint lists which organisations may
  call it.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from typing import Iterable

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import get_settings

PBKDF2_ROUNDS = 120_000
TOKEN_TTL_SECONDS = 8 * 3600
SIGNATURE_WINDOW_SECONDS = 300


# ---------------------------------------------------------------- passwords
def hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), PBKDF2_ROUNDS)
    return f"pbkdf2_sha256${PBKDF2_ROUNDS}${salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, rounds, salt, expected = stored.split("$")
    except ValueError:
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(rounds))
    return hmac.compare_digest(digest.hex(), expected)


# ---------------------------------------------------------------- JWT
def issue_token(username: str, role: str, org: str, display_name: str) -> str:
    now = int(time.time())
    claims = {"sub": username, "role": role, "org": org, "name": display_name, "iat": now, "exp": now + TOKEN_TTL_SECONDS}
    return jwt.encode(claims, get_settings().jwt_secret, algorithm="HS256")


_bearer = HTTPBearer(auto_error=False)


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> dict:
    if creds is None:
        raise HTTPException(status_code=401, detail="Sign in required")
    try:
        return jwt.decode(creds.credentials, get_settings().jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Session expired or invalid token")


def require_roles(*roles: str):
    """Dependency factory: allow only the listed roles (fail-safe default = deny)."""

    def checker(user: dict = Depends(current_user)) -> dict:
        if user.get("role") not in roles:
            raise HTTPException(status_code=403, detail=f"Role '{user.get('role')}' may not perform this action")
        return user

    return checker


# ---------------------------------------------------------------- HMAC between organisations
def _canonical(method: str, path: str, timestamp: str, body: bytes) -> bytes:
    return f"{method.upper()}\n{path}\n{timestamp}\n{hashlib.sha256(body).hexdigest()}".encode()


def sign_request(org_id: str, method: str, path: str, body: bytes) -> dict[str, str]:
    org = get_settings().orgs[org_id]
    ts = str(int(time.time()))
    sig = hmac.new(org.hmac_secret.encode(), _canonical(method, path, ts, body), hashlib.sha256).hexdigest()
    return {"X-Org-Id": org_id, "X-Api-Key": org.api_key, "X-Timestamp": ts, "X-Signature": sig}


def require_org(*allowed: Iterable[str]):
    """Dependency factory: verify a signed call from one of the allowed organisations."""

    async def checker(request: Request) -> str:
        org_id = request.headers.get("X-Org-Id", "")
        org = get_settings().orgs.get(org_id)
        if org is None or org_id not in allowed:
            raise HTTPException(status_code=403, detail="Organisation not permitted to call this endpoint")
        if not hmac.compare_digest(request.headers.get("X-Api-Key", ""), org.api_key):
            raise HTTPException(status_code=401, detail="Invalid API key")
        ts = request.headers.get("X-Timestamp", "0")
        if not ts.isdigit() or abs(time.time() - int(ts)) > SIGNATURE_WINDOW_SECONDS:
            raise HTTPException(status_code=401, detail="Request timestamp outside the allowed window")
        body = await request.body()
        # Path is signed relative to the organisation's own API root, so the
        # signature is the same whether the call is routed in memory or over HTTP.
        path = request.scope.get("path", request.url.path)
        root = request.scope.get("root_path", "")
        rel = path[len(root):] if root and path.startswith(root) else path
        expected = hmac.new(org.hmac_secret.encode(), _canonical(request.method, rel, ts, body), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(request.headers.get("X-Signature", ""), expected):
            raise HTTPException(status_code=401, detail="Signature mismatch: message altered or wrong secret")
        return org_id

    return checker
