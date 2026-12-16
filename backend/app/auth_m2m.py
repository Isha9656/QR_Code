"""
Internal Machine-to-Machine (M2M) Authentication Module for Product C (QR System).
Secures programmatic API communication between VRAJA AI and the QR System.
"""

import secrets
import logging
from fastapi import Request, HTTPException, status
from app.config import get_settings

logger = logging.getLogger("app.auth_m2m")


async def require_internal_service_key(request: Request) -> str:
    """
    Enforces internal service authentication via the X-Internal-Service-Key header.
    Requirements:
    1. Rejects if INTERNAL_SERVICE_ENABLED is False (fail-closed).
    2. Rejects if INTERNAL_SERVICE_KEY is unconfigured (fail-closed).
    3. Rejects if header is missing or blank (401 Unauthorized).
    4. Compares key in constant time (secrets.compare_digest) to prevent timing attacks.
    5. Does not accept user JWT tokens or session cookies.
    6. Never logs service secret values.
    """
    settings = get_settings()

    if not settings.INTERNAL_SERVICE_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Internal Machine-to-Machine service integration is disabled.",
        )

    expected_key = (settings.INTERNAL_SERVICE_KEY or "").strip()
    if not expected_key:
        logger.error("INTERNAL_SERVICE_KEY is unconfigured while internal service is enabled.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Internal service authentication is unconfigured.",
        )

    provided_key = request.headers.get("x-internal-service-key", "").strip()
    if not provided_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing required X-Internal-Service-Key header.",
            headers={"WWW-Authenticate": "ServiceKey"},
        )

    # Constant-time comparison
    if not secrets.compare_digest(provided_key, expected_key):
        logger.warning(
            f"Failed M2M authentication attempt from IP: {request.client.host if request.client else 'unknown'}"
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid internal service key.",
            headers={"WWW-Authenticate": "ServiceKey"},
        )

    return provided_key
