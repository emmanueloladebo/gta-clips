"""
Billing API: catalogue, checkout, subscription state, referrals, and the
provider webhook.

Security posture:
* Every amount comes from the server-side plan catalogue; the client never sends
  one.
* A customer returning from checkout grants nothing. Access is only written from
  a webhook whose signature verified.
* Webhook events are recorded under a unique provider id before processing, so
  duplicates and replays cannot double-apply.
* Admin-only routes use the existing role dependency.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Literal, Optional
from urllib.parse import urlencode, urlsplit

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, Request, Response, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from apps.api.auth import require_admin_user, require_billing_user, require_current_user
from packages.shared import billing, billing_service
from packages.shared.bachs import ProviderNotConfigured, ProviderNotSupported, bachs
from packages.shared.config import settings
from packages.shared.database import get_db
from packages.shared.enums import PaymentProofStatus, SubscriptionStatus, TransactionStatus
from packages.shared.models import (
    Addon,
    BillingAudit,
    PaymentProof,
    Plan,
    PlanVersion,
    Subscription,
    Transaction,
    User,
    WebhookEvent,
)
from packages.shared.storage import storage_manager

logger = logging.getLogger("api.billing")
router = APIRouter(prefix="/api/billing", tags=["billing"])

PROOF_SCREENSHOT_MAX_BYTES = 5 * 1024 * 1024
PROOF_SCREENSHOT_TYPES = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
    "image/gif": "gif",
}


def _validate_payment_link(raw: Optional[str]) -> Optional[str]:
    """Return a safe https payment URL, None for blank, or raise ValueError."""
    cleaned = (raw or "").strip()
    if not cleaned:
        return None
    if len(cleaned) > 1024:
        raise ValueError("Payment link is too long (maximum 1024 characters)")
    if any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
        raise ValueError("Payment link cannot contain spaces or line breaks")
    parsed = urlsplit(cleaned)
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise ValueError("Payment link must be a full https:// address")
    if parsed.username or parsed.password:
        raise ValueError("Payment link cannot include a username or password")
    return cleaned


def _safe_payment_link(raw: Optional[str]) -> Optional[str]:
    """Never expose a malformed stored link to customers."""
    try:
        return _validate_payment_link(raw)
    except ValueError:
        return None


def _sniff_image_type(data: bytes) -> Optional[tuple[str, str]]:
    """Return (content_type, extension) from the file signature, or None."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", "jpg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif", "gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", "webp"
    return None


def _callback_urls(item_type: str, code: str) -> tuple[str, str]:
    base = settings.PUBLIC_BASE_URL.rstrip("/")
    success = urlencode({"billing": "success", "item": item_type, "code": code})
    failure = urlencode({"billing": "failed", "item": item_type, "code": code})
    return f"{base}/?{success}", f"{base}/?{failure}"


def _serialize_proof(
    proof: PaymentProof,
    *,
    username: Optional[str] = None,
    email: Optional[str] = None,
    include_admin_fields: bool = False,
) -> dict:
    data = {
        "id": proof.id,
        "user_id": proof.user_id,
        "item_type": proof.item_type,
        "item_code": proof.item_code,
        "item_name": proof.item_name,
        "amount": str(proof.amount),
        "currency": proof.currency,
        "transaction_ref": proof.transaction_ref,
        "note": proof.note,
        "has_screenshot": bool(proof.proof_key),
        "proof_filename": proof.proof_filename,
        "status": proof.status,
        "admin_note": proof.admin_note,
        "reviewed_by": proof.reviewed_by,
        "reviewed_at": proof.reviewed_at,
        "subscription_id": proof.subscription_id,
        "created_at": proof.created_at,
    }
    if include_admin_fields:
        data.update({
            "username": username,
            "email": email,
            "screenshot_url": (
                f"/api/billing/admin/proofs/{proof.id}/screenshot"
                if proof.proof_key else None
            ),
        })
    return data


# --------------------------------------------------------------------------- #
# Catalogue (customer-facing)
# --------------------------------------------------------------------------- #
@router.get("/plans")
async def list_plans(db: AsyncSession = Depends(get_db)):
    """
    Public price list: the current version of every active plan.

    Deliberately unauthenticated — the pricing page is the first thing a
    visitor sees, before they have an account. It exposes only names and
    prices, never customer data.
    """
    plans = (
        await db.execute(select(Plan).where(Plan.is_active == True).order_by(Plan.sort_order.asc()))  # noqa: E712
    ).scalars().all()

    out = []
    for plan in plans:
        version = (
            await db.execute(
                select(PlanVersion)
                .where(PlanVersion.plan_id == plan.id)
                .order_by(PlanVersion.id.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if version is None:
            continue
        payment_link = _safe_payment_link(version.payment_link)
        out.append({
            "code": plan.code,
            "name": plan.name,
            "price": str(version.amount),
            "currency": version.currency,
            "included_streamers": version.included_streamers,
            "streamer_changes_per_month": version.streamer_changes_per_month,
            # Direct payment links are the public purchase path. A plan is only
            # purchasable once an admin has pasted its valid Bachs link.
            "payment_link": payment_link,
            "purchasable": bool(payment_link),
            "billing": "prepaid" if version.interval == "one_time" else "recurring",
            "period_days": settings.PREPAID_PERIOD_DAYS,
        })
    return {"currency": settings.BILLING_CURRENCY, "plans": out}


# --------------------------------------------------------------------------- #
# Current subscription (customer-facing)
# --------------------------------------------------------------------------- #
@router.get("/subscription")
async def my_subscription(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_billing_user),
):
    """Everything the billing panel shows for the signed-in customer, even after expiry."""
    subscription = (
        await db.execute(
            select(Subscription)
            .where(Subscription.user_id == user.id)
            .order_by(Subscription.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    plan_name = None
    amount = None
    currency = settings.BILLING_CURRENCY
    if subscription and subscription.plan_version_id:
        version = await db.get(PlanVersion, subscription.plan_version_id)
        if version is not None:
            amount = str(version.amount)
            currency = version.currency
            plan = await db.get(Plan, version.plan_id)
            plan_name = plan.name if plan else None

    from packages.shared.activity import get_active_grant, serialize_grant
    from packages.shared.streamer_catalog import replacement_window

    breakdown = await billing.allowance_breakdown(db, user.id)
    access = serialize_grant(await get_active_grant(db, user.id))
    replacement = await replacement_window(db, user.id)
    return {
        "plan": plan_name,
        "status": subscription.status if subscription else None,
        "amount": amount,
        "currency": currency,
        "next_charge_at": subscription.current_period_end if subscription else None,
        "price_locked_until": subscription.price_locked_until if subscription else None,
        "manual_renewal": bool(subscription.manual_renewal) if subscription else False,
        "cancel_at_period_end": bool(subscription.cancel_at_period_end) if subscription else False,
        "allowance": breakdown,
        "access_type": access["access_type"],
        "access_expires_at": access["access_expires_at"],
        "access_seconds_remaining": access["access_seconds_remaining"],
        "access_expired": access["access_expired"],
        "replacement": {
            "limit": replacement["limit"],
            "used": replacement["used"],
            "remaining": replacement["remaining"],
            "period": replacement["period"],
            "period_start": replacement["period_start"],
            "period_end": replacement["period_end"],
        },
    }


# --------------------------------------------------------------------------- #
# Checkout
# --------------------------------------------------------------------------- #
class CheckoutRequest(BaseModel):
    plan_code: str


@router.post("/checkout")
async def start_checkout(
    payload: CheckoutRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_billing_user),
):
    """
    Create a hosted checkout for a plan.

    The price is resolved from the stored plan version, never from the request.
    """
    version = await billing_service.current_plan_version(db, payload.plan_code)
    if version is None:
        raise HTTPException(status_code=404, detail="That plan does not exist")
    if not version.provider_product_id:
        raise HTTPException(
            status_code=409,
            detail=(
                "This plan is not on the payment catalogue yet, so it cannot be sold. "
                "An administrator needs to link it to a Bachs product."
            ),
        )
    # Verified against the live provider: recurring NGN checkouts are refused
    # with NGN_SUBSCRIPTIONS_NOT_AVAILABLE. Refuse here instead of sending the
    # customer to a checkout that will fail.
    if version.interval != "one_time" and not billing.recurring_plans_sellable():
        raise HTTPException(
            status_code=409,
            detail=(
                "Naira recurring billing is not available from the payment provider yet, "
                "so monthly plans cannot be purchased online. Contact us to arrange access."
            ),
        )
    if not bachs.configured:
        raise HTTPException(status_code=503, detail="Payments are not configured on this server")

    transaction = await billing_service.record_transaction(
        db,
        user_id=user.id,
        amount=version.amount,
        currency=version.currency,
        description=f"Plan: {payload.plan_code}",
    )
    await db.commit()

    # Deterministic per transaction, so a retried request cannot double-charge.
    idempotency = hashlib.sha256(f"checkout:{transaction.id}".encode()).hexdigest()[:40]
    success_url, failure_url = _callback_urls("plan", payload.plan_code)

    try:
        session = await bachs.create_checkout_session(
            product_ids=[version.provider_product_id],
            customer={"email": user.email, "name": user.username},
            success_url=success_url,
            cancel_url=failure_url,
            metadata={"user_id": str(user.id), "transaction_id": str(transaction.id)},
            idempotency_key=idempotency,
            billing_currency=version.currency,
        )
    except ProviderNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:  # provider error
        transaction.status = TransactionStatus.FAILED.value
        transaction.failure_reason = str(exc)[:400]
        await db.commit()
        raise HTTPException(status_code=502, detail="The payment provider rejected the checkout") from exc

    transaction.provider_checkout_id = session.get("checkout_id")
    await db.commit()

    return {
        "checkout_url": session.get("checkout_url"),
        "transaction_id": transaction.id,
    }


@router.get("/transactions")
async def my_transactions(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_billing_user),
):
    """The customer's own payment history."""
    rows = (
        await db.execute(
            select(Transaction)
            .where(Transaction.user_id == user.id)
            .order_by(Transaction.id.desc())
            .limit(100)
        )
    ).scalars().all()
    return [
        {
            "id": row.id,
            "date": row.created_at,
            "amount": str(row.amount),
            "currency": row.currency,
            "status": row.status,
            "description": row.description,
            "receipt_url": row.receipt_url,
        }
        for row in rows
    ]


# --------------------------------------------------------------------------- #
# Payment proofs (customer-facing)
# --------------------------------------------------------------------------- #
@router.post("/proofs")
async def submit_payment_proof(
    item_type: str = Form(...),
    item_code: str = Form(...),
    transaction_ref: str = Form(...),
    note: Optional[str] = Form(None),
    screenshot: Optional[UploadFile] = File(None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_billing_user),
):
    """Submit proof of a direct payment-link purchase.

    This records the claim only. It never grants access, creates a
    subscription, or marks anything paid — an admin must approve it.
    """
    kind = (item_type or "").strip().lower()
    code = (item_code or "").strip()
    reference = (transaction_ref or "").strip()
    note_clean = (note or "").strip()
    if kind not in ("plan", "addon"):
        raise HTTPException(status_code=400, detail="Choose a plan or an add-on")
    if not code:
        raise HTTPException(status_code=400, detail="Choose what you paid for")
    if not reference:
        raise HTTPException(status_code=400, detail="Enter the transaction reference from your payment receipt")
    if len(reference) > 128:
        raise HTTPException(status_code=400, detail="Transaction reference is too long")
    if len(note_clean) > 1000:
        raise HTTPException(status_code=400, detail="Note is too long (maximum 1000 characters)")

    if kind == "plan":
        plan = (await db.execute(select(Plan).where(Plan.code == code))).scalar_one_or_none()
        if plan is None:
            raise HTTPException(status_code=404, detail="That plan does not exist")
        if not plan.is_active:
            raise HTTPException(status_code=409, detail="That plan is not available")
        version = await billing_service.current_plan_version(db, code)
        if version is None:
            raise HTTPException(status_code=409, detail="That plan has no configured version")
        item_name = plan.name
        plan_version_id: Optional[int] = version.id
        addon_id: Optional[int] = None
        amount = version.amount
        currency = version.currency
    else:
        addon = (await db.execute(select(Addon).where(Addon.code == code))).scalar_one_or_none()
        if addon is None:
            raise HTTPException(status_code=404, detail="That add-on does not exist")
        if not addon.is_active:
            raise HTTPException(status_code=409, detail="That add-on is not available yet")
        item_name = addon.name
        plan_version_id = None
        addon_id = addon.id
        amount = addon.amount
        currency = addon.currency

    duplicate = (
        await db.execute(
            select(PaymentProof.id).where(
                func.lower(PaymentProof.transaction_ref) == reference.lower(),
                PaymentProof.status.in_(
                    (PaymentProofStatus.PENDING.value, PaymentProofStatus.APPROVED.value)
                ),
            ).limit(1)
        )
    ).scalar_one_or_none()
    if duplicate is not None:
        raise HTTPException(
            status_code=409,
            detail="A payment proof with that transaction reference was already submitted.",
        )

    proof_key = None
    proof_content_type = None
    proof_filename = None
    if screenshot is not None and (screenshot.filename or "").strip():
        content_type = (screenshot.content_type or "").lower().split(";")[0].strip()
        ext = PROOF_SCREENSHOT_TYPES.get(content_type)
        if not ext:
            raise HTTPException(
                status_code=400,
                detail="Screenshot must be a PNG, JPG, WebP or GIF image",
            )
        data = await screenshot.read(PROOF_SCREENSHOT_MAX_BYTES + 1)
        if not data:
            raise HTTPException(status_code=400, detail="The screenshot file is empty")
        if len(data) > PROOF_SCREENSHOT_MAX_BYTES:
            raise HTTPException(status_code=413, detail="Screenshot must be 5 MB or smaller")
        detected = _sniff_image_type(data)
        if detected is None or detected[1] != ext:
            raise HTTPException(
                status_code=400,
                detail="Screenshot must be a real PNG, JPG, WebP or GIF image",
            )
        proof_content_type, _ = detected
        proof_key = f"payment-proofs/{user.id}/{uuid.uuid4().hex}.{ext}"
        try:
            await asyncio.to_thread(
                storage_manager.upload_bytes_to_r2, data, proof_key, proof_content_type
            )
        except Exception as exc:
            logger.exception("Failed to store payment proof screenshot")
            raise HTTPException(
                status_code=502, detail="Could not store the screenshot. Please try again."
            ) from exc
        proof_filename = (screenshot.filename or "")[:255] or None

    proof = PaymentProof(
        user_id=user.id,
        item_type=kind,
        item_code=code,
        item_name=item_name,
        plan_version_id=plan_version_id,
        addon_id=addon_id,
        amount=amount,
        currency=currency,
        transaction_ref=reference,
        note=note_clean or None,
        proof_key=proof_key,
        proof_content_type=proof_content_type,
        proof_filename=proof_filename,
        status=PaymentProofStatus.PENDING.value,
    )
    db.add(proof)
    await db.flush()
    db.add(BillingAudit(
        actor=user.username,
        action="payment_proof_submitted",
        target_type="payment_proof",
        target_id=str(proof.id),
        after_json={
            "user_id": user.id,
            "item_type": kind,
            "item_code": code,
            "amount": str(amount),
            "currency": currency,
            "transaction_ref": reference,
            "has_screenshot": bool(proof_key),
        },
        reason=f"Payment proof submitted for {kind}: {code}",
    ))
    await db.commit()
    await db.refresh(proof)
    return _serialize_proof(proof)


@router.get("/proofs")
async def my_payment_proofs(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_billing_user),
):
    """The customer's own submitted proofs and their review status."""
    rows = (
        await db.execute(
            select(PaymentProof)
            .where(PaymentProof.user_id == user.id)
            .order_by(PaymentProof.id.desc())
            .limit(50)
        )
    ).scalars().all()
    return [_serialize_proof(row) for row in rows]


# --------------------------------------------------------------------------- #
# Referrals
# --------------------------------------------------------------------------- #
@router.get("/referrals")
async def my_referrals(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_billing_user),
):
    from packages.shared.referrals import referral_progress

    return await referral_progress(db, user.id)


@router.get("/addons")
async def list_addons(db: AsyncSession = Depends(get_db)):
    """Purchasable extras. Only add-ons with an admin-configured link are sold."""
    rows = (
        await db.execute(select(Addon).where(Addon.is_active == True))  # noqa: E712
    ).scalars().all()
    out = []
    for row in rows:
        payment_link = _safe_payment_link(row.payment_link)
        out.append({
            "code": row.code,
            "name": row.name,
            "price": str(row.amount),
            "currency": row.currency,
            "interval": row.interval,
            "period_days": settings.PREPAID_PERIOD_DAYS if row.interval == "one_time" else None,
            "payment_link": payment_link,
            "purchasable": bool(payment_link),
        })
    return out


class AddonCheckoutRequest(BaseModel):
    addon_code: str


@router.post("/checkout/addon")
async def start_addon_checkout(
    payload: AddonCheckoutRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_billing_user),
):
    """
    Buy an extra streamer slot as a one-time purchase.

    The extra slot is granted by the verified webhook, exactly like a plan, and
    it expires with the same period, so it never becomes a permanent change.
    """
    from packages.shared.models import Addon

    addon = (
        await db.execute(select(Addon).where(Addon.code == payload.addon_code))
    ).scalar_one_or_none()
    if addon is None:
        raise HTTPException(status_code=404, detail="That add-on does not exist")
    if not addon.is_active or not addon.provider_product_id:
        raise HTTPException(status_code=409, detail="This add-on is not available for purchase yet")
    if not bachs.configured:
        raise HTTPException(status_code=503, detail="Payments are not configured on this server")

    # An add-on on top of no plan would grant a slot with nothing to clip.
    subscription = (
        await db.execute(
            select(Subscription)
            .where(Subscription.user_id == user.id)
            .order_by(Subscription.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if subscription is None or subscription.status not in (
        SubscriptionStatus.ACTIVE.value,
        SubscriptionStatus.PAST_DUE.value,
    ):
        raise HTTPException(
            status_code=409,
            detail="Choose a plan first, then add extra streamers to it.",
        )

    transaction = await billing_service.record_transaction(
        db,
        user_id=user.id,
        amount=addon.amount,
        currency=addon.currency,
        description=f"Addon: {addon.code}",
    )
    await db.commit()

    idempotency = hashlib.sha256(f"addon:{transaction.id}".encode()).hexdigest()[:40]
    success_url, failure_url = _callback_urls("addon", addon.code)
    try:
        session = await bachs.create_checkout_session(
            product_ids=[addon.provider_product_id],
            customer={"email": user.email, "name": user.username},
            success_url=success_url,
            cancel_url=failure_url,
            metadata={"user_id": str(user.id), "transaction_id": str(transaction.id)},
            idempotency_key=idempotency,
            billing_currency=addon.currency,
        )
    except Exception as exc:
        transaction.status = TransactionStatus.FAILED.value
        transaction.failure_reason = str(exc)[:400]
        await db.commit()
        raise HTTPException(status_code=502, detail="The payment provider rejected the checkout") from exc

    transaction.provider_checkout_id = session.get("checkout_id")
    await db.commit()
    return {"checkout_url": session.get("checkout_url"), "transaction_id": transaction.id}


# --------------------------------------------------------------------------- #
# Webhook
# --------------------------------------------------------------------------- #
# How far apart the signed timestamp and our clock may be. A wider window is
# a replay hole; a narrower one rejects deliveries from a slow provider clock.
WEBHOOK_TOLERANCE_SECONDS = 5 * 60
# Log the winning signature scheme once, so the format is recorded in the log.
_VERIFIED_SCHEME_LOGGED = False


def _key_candidates(secret: str) -> list:
    """The signing key, in every plausible decoding of a whsec_ secret."""
    clean = (secret or "").strip()
    if clean.startswith("whsec_"):
        clean = clean[len("whsec_"):]
    keys = []
    # A 64-character all-hex secret is a 32-byte key written in hex, which is
    # what this account actually has. Try it before base64: hex strings are also
    # valid base64, so the wrong decode silently produces a different key.
    if len(clean) % 2 == 0 and all(c in "0123456789abcdefABCDEF" for c in clean):
        try:
            keys.append(("hex", bytes.fromhex(clean)))
        except ValueError:
            pass
    try:
        keys.append(("b64", base64.b64decode(clean, validate=True)))
    except Exception:
        pass
    keys.append(("utf8", secret.encode("utf-8")))
    return keys


def _signature_candidates(
    raw_body: bytes, webhook_id: Optional[str], timestamp: Optional[str], payload: Dict[str, Any]
) -> list:
    """
    Every string Bachs might be signing.

    Their deliveries carry ``webhook-signature`` and ``webhook-timestamp`` but
    no ``webhook-id`` header, so the Standard Webhooks string (id.ts.body) cannot
    be built from headers alone. The event id is in the body, which is the next
    most likely input. Each candidate is labelled so the log can name the one
    that actually matched.
    """
    body_id = str(payload.get("id") or payload.get("event_id") or "")
    candidates = []
    if body_id and timestamp:
        candidates.append((f"{body_id}.{timestamp}.body", f"{body_id}.{timestamp}.".encode() + raw_body))
    if timestamp:
        candidates.append(("ts.body", f"{timestamp}.".encode() + raw_body))
    if webhook_id and timestamp:
        candidates.append(("hdr_id.ts.body", f"{webhook_id}.{timestamp}.".encode() + raw_body))
    candidates.append(("body", raw_body))
    return candidates


def _verify_signature(
    raw_body: bytes,
    signature: Optional[str],
    secret: str,
    webhook_id: Optional[str] = None,
    timestamp: Optional[str] = None,
    payload: Optional[Dict[str, Any]] = None,
) -> tuple:
    """
    Verify a Bachs webhook, returning ``(ok, scheme_label)``.

    Multiple schemes are tried because Bachs' published docs do not pin the
    exact signed string and a real delivery showed no ``webhook-id`` header.
    The scheme that matches is logged once, which is how this was narrowed down
    from a live delivery rather than a guess.
    """
    if not secret or not signature:
        return False, "missing secret or signature"

    if timestamp:
        try:
            skew = abs(int(datetime.now(timezone.utc).timestamp()) - int(timestamp))
            if skew > WEBHOOK_TOLERANCE_SECONDS:
                return False, f"stale timestamp ({skew}s)"
        except (TypeError, ValueError):
            return False, "bad timestamp"

    tokens = []
    for token in signature.split():
        _version, _, candidate = token.partition(",")
        tokens.append((candidate or token).strip())
        if candidate:
            # Some senders include the scheme prefix; accept a raw digest too.
            tokens.append(token.strip())
    tokens = [t for t in tokens if t]

    for key_label, key in _key_candidates(secret):
        for scheme, message in _signature_candidates(raw_body, webhook_id, timestamp, payload or {}):
            digest = hmac.new(key, message, hashlib.sha256).digest()
            for encoding, value in (("b64", base64.b64encode(digest).decode()),
                                    ("hex", digest.hex())):
                for token in tokens:
                    if hmac.compare_digest(value, token):
                        return True, f"{scheme}/{key_label}/{encoding}"
    return False, "no scheme matched"


async def _record_webhook(
    db: AsyncSession, event_id: str, event_type: str, payload: Dict[str, Any]
) -> Optional[WebhookEvent]:
    """Insert the event once. Returns None when it was already seen."""
    existing = (
        await db.execute(select(WebhookEvent).where(WebhookEvent.event_id == event_id))
    ).scalar_one_or_none()
    if existing is not None:
        return None
    row = WebhookEvent(event_id=event_id, event_type=event_type, payload=payload)
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


async def _handle_collection_succeeded(db: AsyncSession, payload: Dict[str, Any]) -> str:
    """
    Fulfil a verified payment: activate the subscription it paid for.

    The user and plan come from our own metadata where present, and every lookup
    is scoped to a real subscription record; an event we cannot map is recorded
    and ignored rather than guessing.
    """
    data = payload.get("data") or payload
    metadata = data.get("metadata") or {}
    user_id = metadata.get("user_id")
    transaction_id = metadata.get("transaction_id")

    # Amount check: never trust an event whose amount disagrees with our record.
    #
    # Bachs may add a processing fee that the customer pays on top (a real
    # sandbox charge was 7,105.00 against a 7,000.00 product, with
    # settlement_amount 7,000.00). The merchant receives the settlement figure,
    # so that is what must match our recorded price; comparing the gross charge
    # would reject every fee-bearing payment.
    amount = data.get("settlement_amount") or data.get("amount")
    currency = data.get("settlement_currency") or data.get("currency")

    transaction = None
    if transaction_id:
        try:
            transaction = await db.get(Transaction, int(transaction_id))
        except (TypeError, ValueError):
            transaction = None

    if transaction is None and user_id:
        try:
            transaction = (
                await db.execute(
                    select(Transaction)
                    .where(Transaction.user_id == int(user_id))
                    .order_by(Transaction.id.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
        except (TypeError, ValueError):
            transaction = None

    if transaction is None:
        return "ignored: no matching transaction"

    if amount is not None:
        try:
            paid = Decimal(str(amount))
        except Exception:
            paid = None
        recorded = Decimal(str(transaction.amount))
        if paid is None or abs(paid - recorded) > Decimal("0.01"):
            logger.error(
                "Webhook amount mismatch for transaction %s: provider %s vs recorded %s",
                transaction.id, amount, transaction.amount,
            )
            return "rejected: amount mismatch"

    user = await db.get(User, transaction.user_id)
    if user is None:
        return "ignored: user missing"

    kind, _, code = (transaction.description or "").partition(":")
    kind = kind.strip()
    code = code.strip()

    transaction.status = TransactionStatus.SUCCEEDED.value
    transaction.provider_reference = data.get("id") or data.get("reference")
    transaction.verified_at = datetime.now(timezone.utc)
    await db.commit()

    # An add-on purchase extends the allowance for the same prepaid period
    # instead of changing the plan.
    if kind == "Addon":
        from packages.shared.models import Addon

        addon = (
            await db.execute(select(Addon).where(Addon.code == code))
        ).scalar_one_or_none()
        if addon is None:
            return "ignored: add-on missing"

        subscription = (
            await db.execute(
                select(Subscription)
                .where(Subscription.user_id == user.id)
                .order_by(Subscription.id.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        expires = subscription.current_period_end if subscription else None
        await billing.grant_entitlement(
            db,
            user_id=user.id,
            source="paid_addon",
            quantity=1,
            subscription_id=subscription.id if subscription else None,
            expires_at=expires,
            reason=f"Paid add-on: {addon.name}",
            created_by="payment",
        )
        await db.commit()
        return f"granted {addon.name} to user {user.id}"

    version = await billing_service.current_plan_version(db, code)
    if version is None:
        return "ignored: plan missing"

    await billing_service.activate_subscription(
        db,
        user=user,
        plan_version=version,
        provider_subscription_id=data.get("subscription_id"),
        provider_customer_id=data.get("customer_id"),
        # A one-time naira payment is a prepaid period, not auto-renewal.
        manual_renewal=bool(data.get("one_time")) or currency == "NGN",
    )
    return f"activated subscription for user {user.id}"


async def _handle_subscription_event(
    db: AsyncSession, event_type: str, payload: Dict[str, Any]
) -> str:
    """
    Keep our subscription row in step with Bachs' own subscription record.

    Bachs owns the billing clock, so its dates win. We only mirror status and
    period, and we never create a subscription from this event alone — access is
    still granted by the verified payment that produced it.
    """
    data = payload.get("data") or payload
    subscription_id = str(
        data.get("subscription_id")
        or data.get("id")
        or (data.get("subscription") or {}).get("id")
        or ""
    )
    if not subscription_id:
        return "ignored: no subscription id"

    row = (
        await db.execute(
            select(Subscription).where(Subscription.provider_subscription_id == subscription_id)
        )
    ).scalar_one_or_none()
    if row is None:
        # We have not recorded that provider subscription yet. Nothing to mirror.
        return "ignored: unknown provider subscription"

    if event_type == "customer.subscription.deleted":
        row.status = SubscriptionStatus.CANCELLED.value
    else:
        remote_status = str(data.get("status") or "").lower()
        if remote_status in ("active", "trialing"):
            row.status = SubscriptionStatus.ACTIVE.value
        elif remote_status in ("past_due", "unpaid"):
            row.status = SubscriptionStatus.PAST_DUE.value
        elif remote_status in ("canceled", "cancelled"):
            row.status = SubscriptionStatus.CANCELLED.value
        for src, attr in (("current_period_end", "current_period_end"), ("expires_at", "current_period_end")):
            value = data.get(src)
            if isinstance(value, str) and value:
                try:
                    setattr(row, attr, datetime.fromisoformat(value.replace("Z", "+00:00")))
                except ValueError:
                    pass
                break

    await db.commit()
    return f"mirrored {event_type} for subscription {row.id}"


@router.post("/webhooks/bachs")
async def bachs_webhook(
    request: Request,
    db: AsyncSession = Depends(get_db),
    webhook_id: Optional[str] = Header(default=None, alias="webhook-id"),
    webhook_timestamp: Optional[str] = Header(default=None, alias="webhook-timestamp"),
    webhook_signature: Optional[str] = Header(default=None, alias="webhook-signature"),
    # Older/alternate header names, kept so a provider change does not break us.
    x_bachs_signature: Optional[str] = Header(default=None),
    x_bachs_timestamp: Optional[str] = Header(default=None),
    x_bachs_id: Optional[str] = Header(default=None),
):
    """
    Receive a Bachs event.

    Returns 2xx for anything already handled so the provider stops retrying, and
    401 only when the signature is invalid.
    """
    raw = await request.body()
    secret = (settings.BACHS_WEBHOOK_SECRET or bachs.webhook_secret or "").strip()

    # Header names are not guaranteed across versions or keys; scan for them so
    # a name change does not silently break every delivery.
    hdrs = {k.lower(): v for k, v in request.headers.items()}
    signature = (
        webhook_signature or x_bachs_signature or hdrs.get("webhook-signature")
        or hdrs.get("x-bachs-signature") or hdrs.get("bachs-signature")
    )
    timestamp = (
        webhook_timestamp or x_bachs_timestamp or hdrs.get("webhook-timestamp")
        or hdrs.get("x-bachs-timestamp") or hdrs.get("bachs-timestamp")
    )
    event_header_id = (
        webhook_id or x_bachs_id or hdrs.get("webhook-id") or hdrs.get("x-webhook-id")
        or hdrs.get("svix-id") or hdrs.get("x-bachs-id") or hdrs.get("bachs-id")
        or hdrs.get("webhook_id")
    )

    # Parse before verifying: the event id inside the body is one of the strings
    # Bachs may sign, and it is absent from the headers.
    try:
        _peek = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(status_code=400, detail="Malformed payload")

    ok, scheme = _verify_signature(
        raw, signature, secret,
        webhook_id=event_header_id, timestamp=timestamp, payload=_peek,
    )
    if not ok:
        logger.warning(
            "Rejected webhook (%s). headers=%s ts=%s bytes=%s",
            scheme, sorted(dict(request.headers).keys()), timestamp, len(raw),
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid signature")
    if not _VERIFIED_SCHEME_LOGGED:
        logger.info("Bachs webhook signature verified with scheme %s", scheme)
        globals()["_VERIFIED_SCHEME_LOGGED"] = True
        # Record the exact headers once, so the format is documented from a real
        # delivery rather than from documentation that does not pin it.
        logger.info(
            "Bachs webhook headers: %s",
            {k: (v[:24] + "…" if len(v) > 24 else v) for k, v in hdrs.items() if "sign" in k or "webhook" in k or "bachs" in k or "svix" in k},
        )

    payload = _peek

    event_id = str(payload.get("id") or payload.get("event_id") or "")
    event_type = str(payload.get("type") or payload.get("event") or "unknown")
    if not event_id:
        # Without a stable id we cannot dedupe, so refuse rather than risk a replay.
        raise HTTPException(status_code=400, detail="Event id is required")

    row = await _record_webhook(db, event_id, event_type, payload)
    if row is None:
        return {"status": "duplicate"}

    try:
        # Event names verified against the live webhook endpoint catalogue:
        # checkout.completed, collection.succeeded, collection.failed,
        # collection.underpaid, customer.subscription.*, invoice.paid,
        # invoice.payment_failed, refund.*, dispute.*, payout.*.
        if event_type in ("collection.succeeded", "payment.succeeded", "checkout.completed"):
            result = await _handle_collection_succeeded(db, payload)
        elif event_type in (
            "collection.failed", "payment.failed",
            "collection.underpaid", "invoice.payment_failed",
        ):
            data = payload.get("data") or {}
            metadata = data.get("metadata") or {}
            try:
                user_id = int(metadata.get("user_id"))
            except (TypeError, ValueError):
                user_id = None
            if user_id:
                await billing_service.mark_subscription_past_due(db, user_id=user_id)
                result = f"marked user {user_id} past due"
            else:
                result = "ignored: no user"
        elif event_type in (
            "customer.subscription.created",
            "customer.subscription.updated",
            "customer.subscription.deleted",
        ):
            result = await _handle_subscription_event(db, event_type, payload)
        else:
            result = "ignored: unhandled event type"
        row.processed_at = datetime.now(timezone.utc)
    except Exception as exc:  # keep the record for inspection
        row.error = str(exc)[:1000]
        logger.exception("Webhook %s failed", event_id)
        result = "error"
    await db.commit()
    return {"status": result}


# --------------------------------------------------------------------------- #
# Admin
# --------------------------------------------------------------------------- #
def _admin_plan_link_row(plan: Plan, version: PlanVersion) -> dict:
    payment_link = _safe_payment_link(version.payment_link)
    success_url, failure_url = _callback_urls("plan", plan.code)
    return {
        "item_type": "plan",
        "code": plan.code,
        "name": plan.name,
        "price": str(version.amount),
        "currency": version.currency,
        "included_streamers": version.included_streamers,
        "streamer_changes_per_month": version.streamer_changes_per_month,
        "plan_version_id": version.id,
        "payment_link": payment_link,
        "purchasable": bool(payment_link),
        "billing": "prepaid" if version.interval == "one_time" else "recurring",
        "period_days": settings.PREPAID_PERIOD_DAYS,
        "success_url": success_url,
        "failure_url": failure_url,
    }


def _admin_addon_link_row(addon: Addon) -> dict:
    payment_link = _safe_payment_link(addon.payment_link)
    success_url, failure_url = _callback_urls("addon", addon.code)
    return {
        "item_type": "addon",
        "code": addon.code,
        "name": addon.name,
        "price": str(addon.amount),
        "currency": addon.currency,
        "interval": addon.interval,
        "period_days": settings.PREPAID_PERIOD_DAYS if addon.interval == "one_time" else None,
        "addon_id": addon.id,
        "is_active": bool(addon.is_active),
        "payment_link": payment_link,
        "purchasable": bool(payment_link),
        "success_url": success_url,
        "failure_url": failure_url,
    }


@router.get("/admin/payment-links")
async def admin_payment_links(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    """Plans and add-ons with their current payment link and callback URLs."""
    plans = (
        await db.execute(
            select(Plan).where(Plan.is_active == True).order_by(Plan.sort_order.asc())  # noqa: E712
        )
    ).scalars().all()
    plan_rows = []
    for plan in plans:
        version = await billing_service.current_plan_version(db, plan.code)
        if version is None:
            continue
        plan_rows.append(_admin_plan_link_row(plan, version))

    addons = (
        await db.execute(select(Addon).order_by(Addon.id.asc()))
    ).scalars().all()
    return {
        "currency": settings.BILLING_CURRENCY,
        "period_days": settings.PREPAID_PERIOD_DAYS,
        "plans": plan_rows,
        "addons": [_admin_addon_link_row(addon) for addon in addons],
    }


class PaymentLinkRequest(BaseModel):
    item_type: Literal["plan", "addon"]
    item_code: str = Field(min_length=1, max_length=64)
    payment_link: Optional[str] = Field(default=None, max_length=1024)


@router.put("/admin/payment-links")
async def admin_set_payment_link(
    payload: PaymentLinkRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    """Save or clear the exact Bachs payment link used by the buy buttons."""
    try:
        link = _validate_payment_link(payload.payment_link)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    code = payload.item_code.strip()
    if payload.item_type == "plan":
        plan = (await db.execute(select(Plan).where(Plan.code == code))).scalar_one_or_none()
        if plan is None:
            raise HTTPException(status_code=404, detail="Plan not found")
        version = await billing_service.current_plan_version(db, code)
        if version is None:
            raise HTTPException(status_code=404, detail="That plan has no configured version")
        before = version.payment_link
        version.payment_link = link
        db.add(BillingAudit(
            actor=admin.username,
            action="payment_link_updated",
            target_type="plan",
            target_id=str(plan.id),
            before_json={"payment_link": before, "plan_version_id": version.id},
            after_json={"payment_link": link, "plan_version_id": version.id},
            reason=f"Payment link for plan {plan.code}",
        ))
        await db.commit()
        return _admin_plan_link_row(plan, version)

    addon = (await db.execute(select(Addon).where(Addon.code == code))).scalar_one_or_none()
    if addon is None:
        raise HTTPException(status_code=404, detail="Add-on not found")
    before = addon.payment_link
    before_active = bool(addon.is_active)
    addon.payment_link = link
    if link:
        # Setting a real payment link makes the add-on available to customers.
        addon.is_active = True
    db.add(BillingAudit(
        actor=admin.username,
        action="payment_link_updated",
        target_type="addon",
        target_id=str(addon.id),
        before_json={"payment_link": before, "is_active": before_active},
        after_json={"payment_link": link, "is_active": bool(addon.is_active)},
        reason=f"Payment link for add-on {addon.code}",
    ))
    await db.commit()
    return _admin_addon_link_row(addon)


@router.get("/admin/proofs")
async def admin_list_payment_proofs(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    """Admin review queue. Screenshots are served by a separate auth'd endpoint."""
    if status_filter and status_filter not in ("all", "pending", "approved", "rejected"):
        raise HTTPException(status_code=400, detail="Invalid proof status filter")
    stmt = (
        select(PaymentProof, User.username, User.email)
        .join(User, User.id == PaymentProof.user_id)
    )
    if status_filter and status_filter != "all":
        stmt = stmt.where(PaymentProof.status == status_filter)
    rows = (
        await db.execute(
            stmt.order_by(PaymentProof.created_at.desc(), PaymentProof.id.desc()).limit(500)
        )
    ).all()
    return [
        _serialize_proof(
            proof, username=username, email=email, include_admin_fields=True
        )
        for proof, username, email in rows
    ]


@router.get("/admin/proofs/{proof_id}/screenshot")
async def admin_payment_proof_screenshot(
    proof_id: int,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    proof = await db.get(PaymentProof, proof_id)
    if proof is None or not proof.proof_key:
        raise HTTPException(status_code=404, detail="No screenshot for this payment proof")
    try:
        data = await asyncio.to_thread(storage_manager.get_r2_object_bytes, proof.proof_key)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Screenshot file not found") from exc
    except Exception as exc:
        logger.exception("Failed to read payment proof screenshot %s", proof.id)
        raise HTTPException(status_code=502, detail="Could not load the screenshot") from exc
    return Response(
        content=data,
        media_type=proof.proof_content_type or "application/octet-stream",
        headers={"Cache-Control": "private, no-store"},
    )


class ProofReviewRequest(BaseModel):
    action: Literal["approve", "reject"]
    duration_days: Optional[int] = Field(default=None, ge=1, le=3650)
    admin_note: Optional[str] = Field(default=None, max_length=1000)


@router.post("/admin/proofs/{proof_id}/review")
async def admin_review_payment_proof(
    proof_id: int,
    payload: ProofReviewRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    """Approve a proof into a plan/add-on or reject it. Never auto-approves."""
    proof = await db.get(PaymentProof, proof_id)
    if proof is None:
        raise HTTPException(status_code=404, detail="Payment proof not found")
    if proof.status != PaymentProofStatus.PENDING.value:
        raise HTTPException(status_code=409, detail="This payment proof has already been reviewed")
    user = await db.get(User, proof.user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")

    if payload.action == "reject":
        reviewed = await billing_service.reject_payment_proof(
            db,
            proof=proof,
            admin_username=admin.username,
            note=payload.admin_note,
        )
    else:
        try:
            reviewed = await billing_service.approve_payment_proof(
                db,
                proof=proof,
                admin_username=admin.username,
                duration_days=payload.duration_days,
                note=payload.admin_note,
            )
        except ValueError as exc:
            await db.rollback()
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    return {
        "proof": _serialize_proof(
            reviewed,
            username=user.username,
            email=user.email,
            include_admin_fields=True,
        ),
        "allowance": await billing.allowance_breakdown(db, user.id),
    }


class PlanVersionRequest(BaseModel):
    plan_code: str
    amount: str
    included_streamers: int
    streamer_changes_per_month: int = 2
    provider_product_id: Optional[str] = None


@router.post("/admin/plan-versions")
async def create_plan_version(
    payload: PlanVersionRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    """
    Publish a new price for a plan.

    A new immutable version is created; existing subscriptions keep the version
    they are on, which is how a price change cannot rewrite history.
    """
    from decimal import Decimal, InvalidOperation

    plan = (await db.execute(select(Plan).where(Plan.code == payload.plan_code))).scalar_one_or_none()
    if plan is None:
        raise HTTPException(status_code=404, detail="Plan not found")
    try:
        amount = Decimal(payload.amount)
    except (InvalidOperation, TypeError) as exc:
        raise HTTPException(status_code=400, detail="Amount must be a decimal string") from exc
    if amount <= 0:
        raise HTTPException(status_code=400, detail="Amount must be positive")

    previous = await billing_service.current_plan_version(db, payload.plan_code)
    version = PlanVersion(
        plan_id=plan.id,
        currency=settings.BILLING_CURRENCY,
        amount=amount,
        included_streamers=max(1, payload.included_streamers),
        streamer_changes_per_month=max(0, payload.streamer_changes_per_month),
        interval="one_time",
        provider_product_id=(payload.provider_product_id or "").strip() or None,
        created_by=admin.username,
    )
    db.add(version)
    db.add(BillingAudit(
        actor=admin.username,
        action="plan_price_changed",
        target_type="plan",
        target_id=str(plan.id),
        before_json={"amount": str(previous.amount) if previous else None},
        after_json={"amount": str(amount), "currency": settings.BILLING_CURRENCY},
        reason=f"New version for {plan.code}",
    ))
    await db.commit()
    await db.refresh(version)
    return {
        "plan_version_id": version.id,
        "amount": str(version.amount),
        "currency": version.currency,
        "note": "Existing subscriptions stay on their previous version.",
    }


@router.get("/admin/overview")
async def admin_overview(
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    return await billing_service.billing_overview(db)


@router.get("/admin/users/{user_id}/billing")
async def admin_user_billing(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    from packages.shared.activity import get_active_grant, serialize_grant
    from packages.shared.streamer_catalog import replacement_window

    subscription = (
        await db.execute(
            select(Subscription)
            .where(Subscription.user_id == user_id)
            .order_by(Subscription.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    access = serialize_grant(await get_active_grant(db, user_id))
    replacement = await replacement_window(db, user_id)
    return {
        "user_id": user_id,
        "username": user.username,
        "is_active": bool(user.is_active),
        "allowance": await billing.allowance_breakdown(db, user_id),
        "assigned_streamers": await billing.assigned_streamer_count(db, user_id),
        "access_type": access["access_type"],
        "access_expires_at": access["access_expires_at"],
        "access_expired": access["access_expired"],
        "replacement": {
            "limit": replacement["limit"],
            "used": replacement["used"],
            "remaining": replacement["remaining"],
            "period": replacement["period"],
            "period_start": replacement["period_start"],
            "period_end": replacement["period_end"],
        },
        "subscription": {
            "status": subscription.status if subscription else None,
            "period_start": subscription.current_period_start if subscription else None,
            "period_end": subscription.current_period_end if subscription else None,
            "price_locked_until": subscription.price_locked_until if subscription else None,
            "manual_renewal": bool(subscription.manual_renewal) if subscription else False,
            "is_grandfathered": bool(subscription.is_grandfathered) if subscription else False,
            "plan_version_id": subscription.plan_version_id if subscription else None,
        } if subscription else None,
    }


@router.post("/admin/users/{user_id}/entitlements")
async def admin_grant_entitlement(
    user_id: int,
    quantity: int = 1,
    days: Optional[int] = None,
    reason: str = "",
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    """Grant free slots. Requires a reason and is audit-logged."""
    if not reason.strip():
        raise HTTPException(status_code=400, detail="A reason is required for a manual grant")
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")

    expires = datetime.now(timezone.utc) + timedelta(days=days) if days else None
    await billing.grant_entitlement(
        db,
        user_id=user_id,
        source="admin",
        quantity=max(1, quantity),
        expires_at=expires,
        reason=reason,
        created_by=admin.username,
    )
    db.add(BillingAudit(
        actor=admin.username,
        action="grant_entitlement",
        target_type="user",
        target_id=str(user_id),
        after_json={"quantity": quantity, "expires_at": expires.isoformat() if expires else None},
        reason=reason,
    ))
    await db.commit()
    return {"allowance": await billing.allowance_breakdown(db, user_id)}


class AttachPlanRequest(BaseModel):
    plan_code: str
    duration_days: int = Field(ge=1, le=3650)
    note: Optional[str] = Field(default=None, max_length=500)


@router.post("/admin/users/{user_id}/attach-plan")
async def admin_attach_plan(
    user_id: int,
    payload: AttachPlanRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin_user),
):
    """Attach a plan after a manual payment, with an explicit duration.

    Starts now, replaces a trial immediately, and expires the plan slots and
    access after ``duration_days``. Audit log only — no payment transaction is
    created because the payment did not go through the gateway.
    """
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    if user.is_admin:
        raise HTTPException(status_code=400, detail="Plans attach to clipper accounts, not admins")

    plan = (await db.execute(select(Plan).where(Plan.code == payload.plan_code))).scalar_one_or_none()
    if plan is None:
        raise HTTPException(status_code=404, detail="Plan not found")
    version = await billing_service.current_plan_version(db, payload.plan_code)
    if version is None:
        raise HTTPException(status_code=404, detail="That plan has no configured version")

    subscription = await billing_service.attach_plan_manually(
        db,
        user=user,
        plan_version=version,
        duration_days=payload.duration_days,
        actor=admin.username,
        note=payload.note,
    )
    return {
        "user_id": user.id,
        "username": user.username,
        "plan_code": plan.code,
        "plan_name": plan.name,
        "included_streamers": version.included_streamers,
        "duration_days": payload.duration_days,
        "subscription_id": subscription.id,
        "status": subscription.status,
        "period_start": subscription.current_period_start,
        "period_end": subscription.current_period_end,
        "allowance": await billing.allowance_breakdown(db, user.id),
    }
