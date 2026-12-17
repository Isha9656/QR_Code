"""Isolated Valkey/Redis client and login namespace helpers for VAJRA QR Management."""

import ipaddress
import logging
import os
import re
from typing import Any, Optional

import redis.asyncio as aioredis
from app.config import get_settings
from app.core.admin_policy import QR_AUTH_NAMESPACE

logger = logging.getLogger("qr.valkey")

LOGIN_PREFIX = f"{QR_AUTH_NAMESPACE}:login:"


def sanitize_credential_log(msg: Any) -> str:
    """Redact passwords, tokens, and secrets from log strings."""
    text = str(msg)
    text = re.sub(r"://([^:@]+)?:([^@]+)@", r"://\1:***@", text)
    text = re.sub(r"(token|secret|password)=([^\s&]+)", r"\1=***", text, flags=re.IGNORECASE)
    return text


def normalize_ip_address(ip: str) -> str:
    raw = (ip or "").strip()
    try:
        return str(ipaddress.ip_address(raw))
    except ValueError:
        return raw[:64] or "unknown"


def get_valkey_url() -> str:
    return (os.getenv("QR_VALKEY_URL") or get_settings().QR_VALKEY_URL or "").strip()


async def get_valkey_client() -> Optional[aioredis.Redis]:
    """
    Create/return a Valkey async client for the current request/event loop.
    Fails closed (returns None) if QR_VALKEY_URL is not configured.
    """
    url = get_valkey_url()
    if not url:
        return None
    try:
        client = aioredis.from_url(
            url,
            encoding="utf-8",
            decode_responses=True,
            socket_connect_timeout=2.0,
            socket_timeout=2.0,
        )
        return client
    except Exception as exc:
        logger.warning("Valkey client initialization failed: %s", sanitize_credential_log(exc))
        return None
