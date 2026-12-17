"""
QR Administrator password recovery using Valkey, HMAC-SHA256 OTPs, and Gmail SMTP.
Namespace is strictly isolated to qr:auth:v1:password-reset:*.
"""

import hashlib
import hmac
import json
import os
import secrets
from datetime import datetime
from typing import Tuple

from fastapi import HTTPException
from redis.exceptions import WatchError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.auth import hash_password
from app.config import get_settings
from app.core.admin_policy import (
    APPROVED_QR_OWNER_EMAIL,
    QR_AUTH_NAMESPACE,
    is_approved_qr_admin,
)
from app.core.email_delivery import send_email
from app.core.valkey_store import get_valkey_client, normalize_ip_address
from app.models import AuditLog, User

TTL = 300          # 5-minute non-sliding expiration
COOLDOWN = 60      # 60-second resend cooldown
MAX_ATTEMPTS = 5   # Maximum 5 verification attempts
PREFIX = f"{QR_AUTH_NAMESPACE}:password-reset:"
INVALID_MSG = "Invalid or expired recovery code."


def _get_otp_secret() -> bytes:
    settings = get_settings()
    raw = (os.getenv("QR_OTP_HMAC_SECRET") or settings.QR_OTP_HMAC_SECRET or "").strip()
    jwt_secret = (os.getenv("SECRET_KEY") or settings.SECRET_KEY or "").strip()
    if len(raw) < 32 or raw == jwt_secret:
        return b""
    return raw.encode("utf-8")


def _digest(secret: bytes, *fields: str) -> str:
    msg = json.dumps([PREFIX, *fields], separators=(",", ":")).encode("utf-8")
    return hmac.new(secret, msg, hashlib.sha256).hexdigest()


def _limited(seconds: int) -> None:
    raise HTTPException(
        status_code=429,
        detail="Too many requests. Try again later.",
        headers={"Retry-After": str(max(1, seconds))},
    )


async def _budget(client, key: str, limit: int, seconds: int) -> None:
    """Fixed-window rate limit counter in Valkey. Denied requests never extend the window."""
    async with client.pipeline(transaction=True) as pipe:
        pipe.incr(key)
        pipe.expire(key, seconds, nx=True)
        pipe.ttl(key)
        count, _, remaining = await pipe.execute()
    if count > limit:
        _limited(remaining if remaining and remaining > 0 else seconds)


def _audit(
    db: Session,
    *,
    user_id: int | None,
    action: str,
    status: str,
    ip: str,
    reason: str | None = None,
) -> None:
    details = json.dumps({"reason": reason}) if reason else None
    db.add(
        AuditLog(
            user_id=user_id,
            action=action,
            entity_type="user",
            entity_id=user_id,
            status=status,
            details=details,
            ip_address=ip[:45] if ip else None,
        )
    )
    db.commit()


async def _prepare(db: Session, ip: str, action: str) -> Tuple[object, str, User, bytes]:
    secret = _get_otp_secret()
    client = await get_valkey_client()
    if client is None or not secret:
        raise RuntimeError("Recovery unavailable")

    ip_key = _digest(secret, "ip", normalize_ip_address(ip))
    account_key = PREFIX + _digest(secret, "account", APPROVED_QR_OWNER_EMAIL)
    await _budget(client, f"{PREFIX}{action}:ip:{ip_key}", 5 if action == "send" else 10, 900)

    user = db.query(User).filter(User.email == APPROVED_QR_OWNER_EMAIL).first()
    if not is_approved_qr_admin(user):
        raise RuntimeError("Recovery unavailable")
    return client, account_key, user, secret


async def issue_code(db: Session, ip: str) -> str:
    """Generate a 6-digit OTP, email it exclusively to APPROVED_QR_OWNER_EMAIL, and store HMAC digest in Valkey."""
    client, account_key, user, secret = await _prepare(db, ip, "send")
    try:
        challenge = secrets.token_hex(16)
        cooldown_key = f"{account_key}:cooldown"
        if not await client.set(cooldown_key, challenge, nx=True, ex=COOLDOWN):
            ttl = await client.ttl(cooldown_key)
            _limited(ttl if ttl and ttl > 0 else COOLDOWN)

        await _budget(client, f"{account_key}:send", 5, 3600)
        await client.delete(account_key)

        code = f"{secrets.randbelow(1_000_000):06d}"
        digest = _digest(secret, str(user.id), user.password_hash, challenge, code)

        await run_in_threadpool(
            send_email,
            recipient=APPROVED_QR_OWNER_EMAIL,
            subject="VAJRA QR Management — Administrator Password Reset",
            body=(
                f"Your VAJRA QR Management System administrator password reset code is: {code}\n\n"
                "This code expires in 5 minutes and can only be used once.\n"
                "This recovery code applies ONLY to the VAJRA QR Management System (/qr/), "
                "not the main VAJRA platform.\n"
                "Never share this code. If you did not request this reset, ignore this email."
            ),
        )

        # Activate challenge only if cooldown lock still belongs to this request
        async with client.pipeline(transaction=True) as pipe:
            await pipe.watch(cooldown_key)
            if await pipe.get(cooldown_key) != challenge:
                raise RuntimeError("Delivery expired")
            pipe.multi()
            pipe.set(account_key, json.dumps([challenge, digest, MAX_ATTEMPTS]), ex=TTL)
            (activated,) = await pipe.execute()
            if not activated:
                raise RuntimeError("Challenge unavailable")

        _audit(db, user_id=user.id, action="admin_recovery_requested", status="success", ip=ip)
        return challenge
    finally:
        await client.aclose()


async def reset_with_code(
    db: Session,
    ip: str,
    challenge: str,
    code: str,
    new_password: str,
) -> None:
    """Atomically verify and consume OTP in Valkey, update password, and invalidate all JWT sessions."""
    client, account_key, user, secret = await _prepare(db, ip, "verify")
    try:
        await _budget(client, f"{account_key}:verify", 20, 900)
        candidate = _digest(secret, str(user.id), user.password_hash, challenge, code)

        for _ in range(MAX_ATTEMPTS + 1):
            try:
                async with client.pipeline(transaction=True) as pipe:
                    await pipe.watch(account_key)
                    raw = await pipe.get(account_key)
                    if not raw:
                        _audit(db, user_id=user.id, action="admin_recovery_failed", status="failed", ip=ip, reason="missing_or_expired")
                        raise HTTPException(400, INVALID_MSG)

                    active, digest, remaining = json.loads(raw)
                    if active != challenge or remaining <= 0:
                        _audit(db, user_id=user.id, action="admin_recovery_failed", status="failed", ip=ip, reason="challenge_mismatch_or_locked")
                        raise HTTPException(400, INVALID_MSG)

                    valid = hmac.compare_digest(candidate, digest)
                    pipe.multi()
                    if valid or remaining == 1:
                        pipe.delete(account_key)
                    else:
                        pipe.set(
                            account_key,
                            json.dumps([active, digest, remaining - 1]),
                            keepttl=True,
                            xx=True,
                        )
                    (committed,) = await pipe.execute()
                    if not committed:
                        continue
                    if not valid:
                        _audit(
                            db,
                            user_id=user.id,
                            action="admin_recovery_failed",
                            status="failed",
                            ip=ip,
                            reason="invalid_otp" if remaining > 1 else "max_attempts_exceeded",
                        )
                        raise HTTPException(400, INVALID_MSG)
                    break
            except WatchError:
                continue
        else:
            raise RuntimeError("Challenge unavailable")

        # Consume first; DB update happens after atomic Valkey consumption.
        new_hash = await run_in_threadpool(hash_password, new_password)
        user.password_hash = new_hash
        user.must_change_password = False
        user.password_changed_at = datetime.utcnow()
        user.token_version = (user.token_version or 1) + 1
        user.failed_login_attempts = 0
        user.locked_until = None
        user.updated_at = datetime.utcnow()
        db.commit()

        _audit(db, user_id=user.id, action="admin_recovery_succeeded", status="success", ip=ip)
    finally:
        await client.aclose()
