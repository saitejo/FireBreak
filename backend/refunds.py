"""The only network boundary for the refund service. Never follow redirects or retry POST."""
from __future__ import annotations

import re

import httpx


class StripeRefunds:
    def __init__(self, key: str, *, transport=None):
        self.live = key.startswith(("sk_live_", "rk_live_"))
        self.client = httpx.Client(
            base_url="https://api.stripe.com/v1/", auth=(key, ""), transport=transport,
            timeout=httpx.Timeout(8, connect=3), follow_redirects=False, trust_env=False,
        )

    def close(self):
        self.client.close()

    @staticmethod
    def _receipt(response, operation):
        if response.status_code != 200:
            return None
        row = response.json()
        if (isinstance(row, dict) and row.get("object") == "refund"
                and isinstance(row.get("id"), str) and re.fullmatch(r"re_[A-Za-z0-9]{1,120}", row["id"])
                and row.get("currency") == "usd" and row.get("charge") == operation["charge"]
                and type(row.get("amount")) is int and row["amount"] == operation["amount_cents"]
                and isinstance(row.get("metadata"), dict)
                and row["metadata"].get("firebreak_operation") == operation["operation_id"]):
            # A receipt proves creation, never final settlement.
            return row["id"]
        return None

    def submit(self, operation):
        charge = operation["charge"]
        try:
            check = self.client.get(f"charges/{charge}")
            check.raise_for_status()
            row = check.json()
            if (not isinstance(row, dict) or row.get("object") != "charge" or row.get("id") != charge
                    or row.get("currency") != "usd" or row.get("livemode") is not self.live
                    or row.get("paid") is not True or row.get("captured") is not True):
                return "declined", None
        except (httpx.HTTPError, ValueError):
            # No refund POST was attempted. Only this side of the boundary can free funds.
            return "declined", None
        try:
            operation_id = operation["operation_id"]
            response = self.client.post("refunds", headers={"Idempotency-Key": "fb_" + operation_id},
                                        data={"charge": charge, "amount": str(operation["amount_cents"]),
                                              "metadata[firebreak_operation]": operation_id})
            receipt = self._receipt(response, operation)
            if receipt:
                return "submitted", receipt
        except (httpx.HTTPError, ValueError):
            pass
        return "unknown", None

    def verify(self, operation, refund_id):
        try:
            response = self.client.get(f"refunds/{refund_id}")
            return self._receipt(response, operation) == refund_id
        except (httpx.HTTPError, ValueError):
            return False
