"""
Bachs.io payment adapter.

Only operations confirmed in Bachs' public documentation are implemented here:

* ``POST /v1/checkout-sessions`` creates a hosted checkout and returns
  ``checkout_id`` / ``checkout_url``.
* Money is a decimal string plus an ISO 4217 currency. Bachs explicitly forbids
  minor units.
* Prices live on Bachs' product catalogue, so the caller passes product ids and
  never an amount we invented.
* The webhook signing secret is per endpoint.

Everything else — subscription cancellation, amount changes, proration, refunds
— is marked unimplemented rather than guessed. Those raise a clear error so a
misleading flow can never be shown to a customer.

Sandbox keys use ``sk_sandbox_`` against ``sandbox-api.bachs.io``; live keys use
``sk_live_`` against ``api.bachs.io``.
"""
from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any, Dict, List, Optional

import httpx

from packages.shared.config import settings

logger = logging.getLogger("bachs")

SANDBOX_BASE = "https://sandbox-api.bachs.io"
LIVE_BASE = "https://api.bachs.io"


class ProviderNotConfigured(RuntimeError):
    """No Bachs credentials are present, so nothing can be charged."""


class ProviderNotSupported(RuntimeError):
    """Bachs does not document this operation; do not pretend it worked."""


def money(value: Decimal | str | int, currency: str = "NGN") -> Dict[str, str]:
    """
    One line item in Bachs' money shape.

    Deliberately a decimal string: their docs say never to use minor units, so
    converting to kobo would be wrong.
    """
    if isinstance(value, Decimal):
        amount = f"{value:.2f}"
    else:
        amount = f"{Decimal(str(value)):.2f}"
    return {"amount": amount, "currency": currency.upper()}


class BachsAdapter:
    def __init__(self) -> None:
        self.api_key = (settings.BACHS_API_KEY or "").strip()
        self.secret_key = (settings.BACHS_SECRET_KEY or "").strip()
        self.webhook_secret = (settings.BACHS_WEBHOOK_SECRET or "").strip()
        sandbox = bool(settings.BACHS_SANDBOX)
        self.base_url = (settings.BACHS_BASE_URL or (SANDBOX_BASE if sandbox else LIVE_BASE)).rstrip("/")

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def _headers(self, idempotency_key: Optional[str] = None) -> Dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        if idempotency_key:
            # Bachs supports idempotency keys; the exact header name is taken
            # from their SDK examples and is the one place this adapter guesses.
            headers["x-idempotency-key"] = idempotency_key
        return headers

    async def create_checkout_session(
        self,
        *,
        product_ids: List[str],
        customer: Dict[str, str],
        success_url: str,
        cancel_url: str,
        metadata: Optional[Dict[str, Any]] = None,
        idempotency_key: Optional[str] = None,
        billing_currency: str = "NGN",
    ) -> Dict[str, Any]:
        """
        Create a hosted checkout for one or more Bachs products.

        The amounts are whatever Bachs has on the catalogue for those products;
        we never send a price, so a tampered client cannot change what is
        charged.
        """
        if not self.configured:
            raise ProviderNotConfigured("Bachs API key is not configured")

        payload = {
            "product_cart": [{"product_id": pid, "quantity": 1} for pid in product_ids],
            "customer": customer,
            "success_url": success_url,
            "cancel_url": cancel_url,
            "billing_currency": billing_currency.upper(),
            "metadata": metadata or {},
        }
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.post(
                f"{self.base_url}/v1/checkout-sessions",
                json=payload,
                headers=self._headers(idempotency_key),
            )
        if resp.status_code >= 300:
            logger.error("Bachs checkout failed (%s): %s", resp.status_code, resp.text[:300])
            raise RuntimeError(f"Bachs checkout failed ({resp.status_code})")
        data = resp.json()
        return {
            "checkout_id": data.get("checkout_id") or data.get("id"),
            "checkout_url": data.get("checkout_url") or data.get("url"),
            "status": data.get("status"),
            "raw": data,
        }

    async def get_webhook_secret(self, endpoint_id: str) -> Optional[str]:
        """Fetch the signing secret for an endpoint, per the documented route."""
        if not self.configured or not endpoint_id:
            return None
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get(
                f"{self.base_url}/v1/webhooks/endpoints/{endpoint_id}/secret",
                headers=self._headers(),
            )
        if resp.status_code >= 300:
            return None
        return (resp.json() or {}).get("secret")

    # ------------------------------------------------------------------
    # Operations Bachs' public docs do not describe. Refuse, do not fake.
    # ------------------------------------------------------------------
    async def cancel_subscription(self, provider_subscription_id: str) -> None:
        raise ProviderNotSupported(
            "Bachs' documented API does not describe subscription cancellation. "
            "Cancellation must be confirmed against their sandbox API before it is offered."
        )

    async def change_subscription_amount(self, *_: Any, **__: Any) -> None:
        raise ProviderNotSupported(
            "Changing an active subscription's recurring amount is not documented. "
            "Additional streamers must be sold as a separate purchase until it is verified."
        )

    async def refund(self, *_: Any, **__: Any) -> None:
        raise ProviderNotSupported(
            "The refund endpoint is not documented. Refunds stay an admin-only, "
            "manually verified workflow until confirmed."
        )


bachs = BachsAdapter()
