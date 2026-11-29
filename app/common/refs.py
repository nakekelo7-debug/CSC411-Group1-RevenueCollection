"""Reference number generation (Factory Method).

Payment references look like  GOV-26-4F7K2Q-8  : prefix, year, six random
characters from an unambiguous alphabet (no 0/O or 1/I), and a check digit.
The check digit lets the EPTC counter catch a mistyped reference before it
even calls the Government system.
"""
from __future__ import annotations

import secrets
from datetime import datetime

ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"


def check_digit(body: str) -> str:
    total = 0
    for i, ch in enumerate(body.replace("-", "")):
        total += (i + 1) * (ALPHABET.index(ch) if ch in ALPHABET else ord(ch))
    return str(total % 10)


def new_payment_reference() -> str:
    body = f"GOV-{datetime.now():%y}-" + "".join(secrets.choice(ALPHABET) for _ in range(6))
    return f"{body}-{check_digit(body)}"


def is_well_formed(ref: str) -> bool:
    parts = ref.strip().upper().split("-")
    if len(parts) != 4 or parts[0] != "GOV" or len(parts[2]) != 6:
        return False
    body = "-".join(parts[:3])
    return check_digit(body) == parts[3]


def receipt_number(branch_code: str, seq: int) -> str:
    return f"EPTC-{branch_code}-{datetime.now():%Y}-{seq:06d}"
