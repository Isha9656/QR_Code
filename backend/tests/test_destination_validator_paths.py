"""Regression tests for canonical path-based destination URL validation."""

import pytest
from app.config import get_settings
from app.services.destination_validator import (
    DestinationValidationError,
    validate_tenant_destination_url,
)


def test_path_based_review_and_card_urls_allowed(monkeypatch):
    monkeypatch.setenv("ALLOWED_DESTINATION_DOMAINS", "vajra-tech.in,vrajaai.com")
    get_settings.cache_clear()

    res_review = validate_tenant_destination_url(
        "https://vajra-tech.in/b/nastaghar/review?table=Table+4",
        expected_tenant_id="nastaghar",
        expected_product_type="review_manager",
    )
    assert res_review["tenant_slug"] == "nastaghar"
    assert res_review["product_type"] == "review_manager"
    assert res_review["table_number"] == "Table 4"

    res_card = validate_tenant_destination_url(
        "https://vajra-tech.in/b/nastaghar/card",
        expected_tenant_id="nastaghar",
        expected_product_type="digital_card",
    )
    assert res_card["tenant_slug"] == "nastaghar"
    assert res_card["product_type"] == "digital_card"


def test_path_based_rejects_port_http_traversal_and_cross_tenant(monkeypatch):
    monkeypatch.setenv("ALLOWED_DESTINATION_DOMAINS", "vajra-tech.in")
    get_settings.cache_clear()

    for bad_url in [
        "http://vajra-tech.in/b/nastaghar/review",
        "https://vajra-tech.in:8443/b/nastaghar/review",
        "https://vajra-tech.in/b/nastaghar/review/../admin",
        "https://vajra-tech.in/b/other-tenant/review",
        "https://vajra-tech.in/b/admin/review",
        "https://evil-vajra-tech.in/b/nastaghar/review",
    ]:
        with pytest.raises(DestinationValidationError):
            validate_tenant_destination_url(
                bad_url,
                expected_tenant_id="nastaghar",
                expected_product_type="review_manager",
            )
