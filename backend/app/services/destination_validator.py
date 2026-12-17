"""
VRAJA AI Destination URL Validator for Product C (QR System).
Validates that QR code destinations strictly match authorized VRAJA AI tenant endpoints,
enforcing domain whitelisting, RFC 1123 subdomains, product-path bindings, and SSRF protection.
"""

import re
import ipaddress
from urllib.parse import urlparse, parse_qs
from typing import Dict, Any, Optional, Set
from fastapi import HTTPException, status
from app.config import get_settings

SLUG_REGEX = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")

RESERVED_SUBDOMAINS: Set[str] = {
    "app", "admin", "api", "auth", "ops", "ops-qr", "qr", "www",
    "mail", "status", "cdn", "static", "staging", "dev", "test",
    "localhost", "internal", "dashboard", "portal", "m2m", "root",
}

ALLOWED_PRODUCT_TYPES: Set[str] = {
    "review_manager",
    "digital_card",
}

DEV_DOMAINS: Set[str] = {
    "lvh.me",
    "localhost",
}


class DestinationValidationError(HTTPException):
    def __init__(self, detail: str, status_code: int = status.HTTP_422_UNPROCESSABLE_ENTITY):
        super().__init__(status_code=status_code, detail=detail)


def validate_tenant_destination_url(
    destination_url: str,
    expected_tenant_id: Optional[str] = None,
    expected_product_type: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Validates a VRAJA AI destination URL.
    
    Invariants:
    1. Scheme must be HTTPS outside local development (HTTP permitted for lvh.me/localhost in dev/test).
    2. Host must match {tenant_slug}.{platform_domain}.
    3. Platform domain must be in settings.ALLOWED_DESTINATION_DOMAINS.
    4. Slug must conform to RFC 1123 and not be reserved.
    5. Path must be '/review' for review_manager, '/card' for digital_card.
    6. No embedded credentials, SSRF targets, loopback IPs, or path traversal.
    """
    settings = get_settings()

    if not destination_url or not isinstance(destination_url, str):
        raise DestinationValidationError("Destination URL must be a non-empty string.")

    cleaned_url = destination_url.strip()
    if any(c.isspace() for c in cleaned_url):
        raise DestinationValidationError("Destination URL cannot contain whitespace.")

    parsed = urlparse(cleaned_url)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise DestinationValidationError(f"Invalid URL scheme '{scheme}'. Only HTTP and HTTPS are permitted.")

    if parsed.username or parsed.password:
        raise DestinationValidationError("Destination URLs with embedded credentials are strictly prohibited.")

    if parsed.port is not None:
        raise DestinationValidationError("Custom ports are prohibited in destination URLs.")

    if ".." in (parsed.path or "").split("/"):
        raise DestinationValidationError("Path traversal segments are prohibited in destination URLs.")

    raw_hostname = (parsed.hostname or "").lower()
    if not raw_hostname:
        raise DestinationValidationError("Invalid URL: missing domain or hostname.")

    # Block direct IP access (raw IPs forbidden as VRAJA AI tenant hosts)
    try:
        ip = ipaddress.ip_address(raw_hostname)
        raise DestinationValidationError(
            f"Direct IP destination '{raw_hostname}' is prohibited. Must use tenant domain name."
        )
    except ValueError:
        pass  # Not an IP address, proceed with domain parsing

    raw_allowed = settings.ALLOWED_DESTINATION_DOMAINS
    if isinstance(raw_allowed, str):
        allowed_domains = [d.strip().lower() for d in raw_allowed.split(",") if d.strip()]
    else:
        allowed_domains = [str(d).strip().lower() for d in raw_allowed if str(d).strip()]

    # Identify matched platform domain (either exact apex path-based or single-label subdomain)
    matched_domain = None
    is_path_based = False
    for pd in allowed_domains:
        if raw_hostname == pd:
            matched_domain = pd
            is_path_based = True
            break
        if raw_hostname.endswith("." + pd):
            matched_domain = pd
            break

    if not matched_domain:
        raise DestinationValidationError(
            f"Domain '{raw_hostname}' is not in allowed domain whitelist ({', '.join(allowed_domains)})."
        )

    # HTTPS Enforcement: HTTP is only permitted on local dev domains (lvh.me, localhost) in dev/test
    is_dev_host = any(matched_domain == d or matched_domain.endswith("." + d) for d in DEV_DOMAINS)
    if not is_dev_host and scheme != "https":
        raise DestinationValidationError("HTTPS is strictly required for production tenant destinations.")

    # Extract candidate tenant slug and product path
    norm_path = (parsed.path or "").rstrip("/")
    detected_product_type = None
    if is_path_based:
        segments = [seg for seg in norm_path.split("/") if seg]
        if len(segments) != 3 or segments[0] != "b" or segments[2] not in ("review", "card"):
            raise DestinationValidationError(
                f"Invalid path-based destination '{parsed.path}'. Expected '/b/{{slug}}/review' or '/b/{{slug}}/card'."
            )
        candidate_slug = segments[1].strip().lower()
        detected_product_type = "review_manager" if segments[2] == "review" else "digital_card"
    else:
        prefix = raw_hostname[: -len("." + matched_domain)]
        parts = prefix.split(".")
        if len(parts) != 1 or not parts[0].strip():
            raise DestinationValidationError(
                f"Multi-level or malformed subdomain '{prefix}' is strictly prohibited. Destination must contain exactly one tenant subdomain label."
            )
        candidate_slug = parts[0].strip().lower()
        if norm_path == "/review":
            detected_product_type = "review_manager"
        elif norm_path == "/card":
            detected_product_type = "digital_card"
        else:
            raise DestinationValidationError(
                f"Invalid destination path '{parsed.path}'. Expected '/review' or '/card'."
            )

    if candidate_slug in RESERVED_SUBDOMAINS:
        raise DestinationValidationError(
            f"Reserved subdomain '{candidate_slug}' cannot be used as a tenant destination."
        )

    if not SLUG_REGEX.match(candidate_slug):
        raise DestinationValidationError(
            f"Tenant subdomain '{candidate_slug}' does not conform to RFC 1123 hostname standards."
        )

    # Tenant Binding Validation (SEC-01)
    if expected_tenant_id:
        norm_expected = str(expected_tenant_id).strip().lower()
        if not norm_expected:
            raise DestinationValidationError("Expected tenant identifier cannot be empty.")

        valid_slug_forms = {
            norm_expected,
            norm_expected.replace("_", "-"),
            norm_expected.replace("_", ""),
        }

        if candidate_slug not in valid_slug_forms:
            raise DestinationValidationError(
                f"Cross-tenant violation: destination slug '{candidate_slug}' does not match requested tenant '{expected_tenant_id}'."
            )

    if expected_product_type:
        norm_expected = expected_product_type.strip().lower()
        if norm_expected not in ALLOWED_PRODUCT_TYPES:
            raise DestinationValidationError(
                f"Invalid product_type '{expected_product_type}'. Allowed: {sorted(list(ALLOWED_PRODUCT_TYPES))}."
            )
        if detected_product_type != norm_expected:
            raise DestinationValidationError(
                f"Destination path '{norm_path}' does not match requested product_type '{expected_product_type}'."
            )

    # Extract optional table parameter from query string
    qs = parse_qs(parsed.query)
    table_number = qs.get("table", [None])[0]

    return {
        "validated_url": cleaned_url,
        "tenant_slug": candidate_slug,
        "product_type": detected_product_type,
        "table_number": table_number,
        "matched_domain": matched_domain,
    }
