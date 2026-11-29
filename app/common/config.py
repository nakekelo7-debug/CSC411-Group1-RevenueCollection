"""Central configuration (Singleton pattern).

Every service reads its settings from one Settings object created once per
process. Values come from environment variables so the same code runs on a
laptop, in Docker and on the cloud host without changes.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

API_VERSION = "v1"
APP_VERSION = "1.0.0"


@dataclass(frozen=True)
class OrgCredentials:
    org_id: str
    api_key: str
    hmac_secret: str


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    jwt_secret: str
    # How organisations reach each other.
    #   "inprocess"  -> HTTP requests are routed in memory to the mounted apps (tests)
    #   a base URL   -> real HTTP over the network, e.g. http://127.0.0.1:8000
    peer_mode: str
    gov_url: str
    eptc_url: str
    ers_url: str
    receipt_printer: str | None
    orgs: dict[str, OrgCredentials] = field(default_factory=dict)


def _env(name: str, default: str) -> str:
    value = os.environ.get(name)
    return value if value else default


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    data_dir = Path(_env("RCS_DATA_DIR", str(Path(__file__).resolve().parents[2] / "data")))
    data_dir.mkdir(parents=True, exist_ok=True)
    base = _env("RCS_PEER_BASE_URL", "inprocess")
    orgs = {
        "GOV": OrgCredentials("GOV", _env("GOV_API_KEY", "gov-demo-key"), _env("GOV_HMAC_SECRET", "gov-demo-secret-change-me")),
        "EPTC": OrgCredentials("EPTC", _env("EPTC_API_KEY", "eptc-demo-key"), _env("EPTC_HMAC_SECRET", "eptc-demo-secret-change-me")),
        "ERS": OrgCredentials("ERS", _env("ERS_API_KEY", "ers-demo-key"), _env("ERS_HMAC_SECRET", "ers-demo-secret-change-me")),
    }
    return Settings(
        data_dir=data_dir,
        jwt_secret=_env("RCS_JWT_SECRET", "local-dev-jwt-secret-change-me-0123456789abcdef"),
        peer_mode="inprocess" if base == "inprocess" else "http",
        gov_url=_env("GOV_URL", f"{base}/gov"),
        eptc_url=_env("EPTC_URL", f"{base}/eptc"),
        ers_url=_env("ERS_URL", f"{base}/ers"),
        receipt_printer=os.environ.get("RECEIPT_PRINTER") or None,
        orgs=orgs,
    )
