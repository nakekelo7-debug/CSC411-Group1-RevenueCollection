"""Payment methods accepted at the post-office counter (Strategy pattern).

The counter code calls `strategy.authorise(amount, details)` without caring
which method the citizen chose. Adding a new channel (e.g. a bank card
terminal from another vendor) means adding one class, not editing the
payment workflow. All authorisations here are SIMULATED.
"""
from __future__ import annotations

import secrets
from abc import ABC, abstractmethod


class PaymentDeclined(Exception):
    pass


class PaymentMethod(ABC):
    code: str

    @abstractmethod
    def authorise(self, amount: float, details: dict) -> dict:
        """Return {'method_ref':..., 'tendered':..., 'change':...} or raise PaymentDeclined."""


class CashPayment(PaymentMethod):
    code = "CASH"

    def authorise(self, amount: float, details: dict) -> dict:
        tendered = round(float(details.get("tendered") or amount), 2)
        if tendered < amount:
            raise PaymentDeclined(f"Cash tendered E{tendered:.2f} is less than E{amount:.2f} due")
        return {"method_ref": "CASH", "tendered": tendered, "change": round(tendered - amount, 2)}


class CardPayment(PaymentMethod):
    code = "CARD"

    def authorise(self, amount: float, details: dict) -> dict:
        last4 = str(details.get("card_last4", ""))
        if len(last4) != 4 or not last4.isdigit():
            raise PaymentDeclined("Card terminal: enter the last 4 digits shown on the slip")
        if last4 == "0000":  # simulated decline for demos/tests
            raise PaymentDeclined("Card declined by issuer (simulated)")
        return {"method_ref": f"AUTH{secrets.randbelow(10**6):06d}/**{last4}", "tendered": amount, "change": 0.0}


class MomoPayment(PaymentMethod):
    code = "MOMO"

    def authorise(self, amount: float, details: dict) -> dict:
        msisdn = str(details.get("momo_number", "")).replace(" ", "")
        if not (msisdn.isdigit() and len(msisdn) == 8 and msisdn[0] == "7"):
            raise PaymentDeclined("MoMo number must be an 8-digit Eswatini mobile number starting with 7")
        return {"method_ref": f"MOMO{secrets.token_hex(4).upper()}", "tendered": amount, "change": 0.0}


STRATEGIES: dict[str, PaymentMethod] = {m.code: m for m in (CashPayment(), CardPayment(), MomoPayment())}


def get_strategy(code: str) -> PaymentMethod:
    try:
        return STRATEGIES[code.upper()]
    except KeyError:
        raise PaymentDeclined(f"Unsupported payment method {code}")
