"""
Reconcile payments that succeeded at the provider but never reached us.

The webhook is the normal path. This exists for the case we actually hit: a
payment completed, every webhook was rejected, and the provider has stopped
retrying — so the customer has paid and has no access. It asks Bachs for the
checkout's real state, verifies the settlement amount against our own record,
and activates exactly what the webhook would have.

Run it as a one-off:
    python -m packages.shared.billing_reconcile            # report only
    python -m packages.shared.billing_reconcile --apply     # grant access
"""
from __future__ import annotations

import asyncio
import logging
from decimal import Decimal
from typing import Any, Dict, List, Optional

import httpx

from packages.shared.bachs import bachs
from packages.shared.config import settings
from packages.shared.database import AsyncSessionLocal
from packages.shared.enums import TransactionStatus
from packages.shared.models import Addon, Transaction, User

logger = logging.getLogger("billing_reconcile")


async def _fetch_checkout(checkout_id: str) -> Optional[Dict[str, Any]]:
    if not bachs.configured or not checkout_id:
        return None
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.get(
            f"{bachs.base_url}/v1/checkout-sessions/{checkout_id}",
            headers={"Authorization": f"Bearer {bachs.api_key}"},
        )
    if resp.status_code >= 300:
        return None
    return resp.json()


async def reconcile_pending_transactions(db, *, apply: bool = False) -> List[Dict[str, Any]]:
    """
    Compare every pending transaction with the provider's own record.

    Returns one row per transaction so a dry run can be inspected before any
    access is granted.
    """
    from packages.shared.billing import grant_entitlement
    from packages.shared.billing_service import activate_subscription, current_plan_version

    # ORM rows, not table rows: the apply path mutates them.
    from sqlalchemy import select

    pending = (
        await db.execute(
            select(Transaction).where(Transaction.status == TransactionStatus.PENDING.value)
        )
    ).scalars().all()

    results: List[Dict[str, Any]] = []
    for row in pending:
        checkout_id = row.provider_checkout_id
        remote = await _fetch_checkout(checkout_id) if checkout_id else None
        if not remote:
            results.append({"transaction_id": row.id, "outcome": "no provider record"})
            continue

        payment_status = (remote.get("payment_status") or "").lower()
        if payment_status != "succeeded":
            results.append({
                "transaction_id": row.id,
                "outcome": f"not paid (status={remote.get('status')}, payment={payment_status})",
            })
            continue

        charge = remote.get("charge") or {}
        settled = charge.get("settlement_amount") or remote.get("settlement_amount") or remote.get("amount")
        try:
            settled_value = Decimal(str(settled))
        except Exception:
            settled_value = None

        if settled_value is None or abs(settled_value - Decimal(str(row.amount))) > Decimal("0.01"):
            results.append({
                "transaction_id": row.id,
                "outcome": f"amount mismatch: settled {settled} vs recorded {row.amount}",
            })
            continue

        kind, _, code = (row.description or "").partition(":")
        kind = kind.strip()
        code = code.strip()

        result = {
            "transaction_id": row.id,
            "user_id": row.user_id,
            "amount": str(row.amount),
            "item": f"{kind}: {code}",
            "outcome": "paid — would activate" if not apply else "activated",
        }

        if apply:
            user = await db.get(User, row.user_id)
            if user is None:
                results.append({"transaction_id": row.id, "outcome": "user missing"})
                continue

            from datetime import datetime, timezone

            row.status = TransactionStatus.SUCCEEDED.value
            row.verified_at = datetime.now(timezone.utc)
            await db.commit()

            if kind == "Addon":
                addon = (
                    await db.execute(__import__("sqlalchemy").select(Addon).where(Addon.code == code))
                ).scalar_one_or_none()
                if addon is not None:
                    await grant_entitlement(
                        db, user_id=user.id, source="paid_addon", quantity=1,
                        reason=f"Reconciled paid add-on: {addon.name}", created_by="reconcile",
                    )
                    await db.commit()
            else:
                version = await current_plan_version(db, code)
                if version is not None:
                    await activate_subscription(
                        db, user=user, plan_version=version, actor="reconcile",
                    )
                else:
                    result["outcome"] = "paid but plan missing"
        results.append(result)

    return results


async def main(apply: bool = False) -> None:
    logging.basicConfig(level=logging.INFO)
    async with AsyncSessionLocal() as db:
        rows = await reconcile_pending_transactions(db, apply=apply)
    for row in rows:
        print(row)


if __name__ == "__main__":
    import sys

    asyncio.run(main(apply="--apply" in sys.argv))
