"""Exclusive QR Administrator ownership policy and HTTPS enforcement."""

import ipaddress
import os
from fastapi import HTTPException, Request
from app.config import get_settings
from app.models import User, UserRole

QR_AUTH_NAMESPACE = "qr:auth:v1"
APPROVED_QR_OWNER_EMAIL = "vajra.techworks@gmail.com"


def normalize_email(email: str | None) -> str:
    return (email or "").strip().lower()


def is_approved_qr_admin(user: User | None) -> bool:
    """
    Both active admin/super_admin role AND the approved VAJRA owner email
    are required to exercise QR administrator privileges.
    """
    if user is None:
        return False
    return (
        bool(user.is_active)
        and user.role in (UserRole.SUPER_ADMIN, UserRole.ADMIN)
        and normalize_email(user.email) == APPROVED_QR_OWNER_EMAIL
    )


def _is_trusted_proxy_peer(peer: str) -> bool:
    settings = get_settings()
    if not peer:
        return False
    if peer.lower() in settings.trusted_proxy_hosts:
        return True
    try:
        addr = ipaddress.ip_address(peer)
        return any(addr in net for net in settings.trusted_proxy_networks)
    except ValueError:
        return False


def get_client_ip(request: Request) -> str:
    """Extract client IP safely, trusting X-Forwarded-For only from TRUSTED_PROXIES."""
    peer = request.client.host if request.client else "unknown"
    if _is_trusted_proxy_peer(peer):
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            first = forwarded.split(",")[0].strip()
            if first:
                return first
        real_ip = request.headers.get("x-real-ip", "").strip()
        if real_ip:
            return real_ip
    return peer


def require_https(request: Request) -> None:
    """
    Enforce HTTPS for administrator recovery endpoints.
    Accepts direct TLS (scheme == 'https') or X-Forwarded-Proto == 'https'
    strictly from explicitly configured TRUSTED_PROXIES.
    Allows testclient in TESTING=1 and loopback in development.
    """
    if request.scope.get("scheme") == "https":
        return

    peer = request.client.host if request.client else ""
    if _is_trusted_proxy_peer(peer):
        proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
        if proto == "https":
            return

    env = (os.getenv("ENVIRONMENT") or get_settings().ENVIRONMENT or "development").strip().lower()
    testing = os.getenv("TESTING", "").strip() == "1"

    if testing and peer == "testclient":
        return

    if env in {"test", "testing", "development", "dev"} and peer:
        try:
            if ipaddress.ip_address(peer).is_loopback and request.url.hostname in {"localhost", "127.0.0.1", "::1"}:
                return
        except ValueError:
            pass

    raise HTTPException(status_code=403, detail="HTTPS required")
