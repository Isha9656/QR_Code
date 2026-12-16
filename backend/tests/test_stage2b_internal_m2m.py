"""
Stage 2B Machine-to-Machine (M2M) Integration Test Suite.

Verifies:
1. Internal M2M Authentication (X-Internal-Service-Key, secret comparison, denial of bearer tokens, disabled/unconfigured handling).
2. Dynamic Tenant Destination Validation (scheme, domain whitelist, tenant slug RFC1123, product paths, SSRF/IP/credential blocking).
3. Automated Inventory Allocation (claiming UNASSIGNED QR, atomic transition, idempotency, conflict detection, exhaustion handling).
4. Multi-Tenant Isolation (scoping queries, deactivation, reassignment, and asset streaming strictly by tenant_id).
5. Lifecycle Transitions (deactivation, reassignment with audit trail, retirement lock).
6. Card QR Asset Streaming (PNG binary streaming, magic bytes verification, redirect verification).
"""

import os
import sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
os.environ["TESTING"] = "1"

import pytest
import sqlite3
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from fastapi.testclient import TestClient

from app.database import Base, get_db
from app.models import QRCode, QRAssignment, QRStatus, AuditLog, User, UserRole
from app.config import get_settings
from app.main import app

TEST_M2M_KEY = "test-internal-service-secret-key-32chars"


@pytest.fixture
def test_db_session(tmp_path):
    """Provides a fresh isolated SQLite database with Phase 1 multi-tenant schema."""
    db_file = str(tmp_path / "test_stage2b.db")
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = TestingSession()
    try:
        yield session, TestingSession
    finally:
        session.close()


@pytest.fixture
def client(test_db_session, monkeypatch):
    """Provides a FastAPI test client wired to the isolated test database and configured M2M key."""
    session, TestingSession = test_db_session

    def override_get_db():
        s = TestingSession()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = override_get_db

    settings = get_settings()
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_KEY", TEST_M2M_KEY)
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_ENABLED", True)
    monkeypatch.setattr(settings, "ALLOWED_DESTINATION_DOMAINS", ["vrajaai.com", "lvh.me", "localhost"])

    client_instance = TestClient(app)
    yield client_instance
    app.dependency_overrides.clear()


@pytest.fixture
def populated_inventory(test_db_session):
    """Seeds unassigned QR codes for allocation testing."""
    session, _ = test_db_session
    qrs = [
        QRCode(qr_id="QR-000101", token="tok101abc101", status=QRStatus.UNASSIGNED),
        QRCode(qr_id="QR-000102", token="tok102def102", status=QRStatus.UNASSIGNED),
        QRCode(qr_id="QR-000103", token="tok103ghi103", status=QRStatus.UNASSIGNED),
        QRCode(qr_id="QR-000104", token="tok104jkl104", status=QRStatus.DISABLED, current_tenant_id="stargym"),
        QRCode(qr_id="QR-000105", token="tok105mno105", status=QRStatus.RETIRED, current_tenant_id="old_tenant"),
    ]
    for q in qrs:
        session.add(q)
    session.commit()
    return qrs


# ============================================================================
# 1. M2M AUTHENTICATION TESTS
# ============================================================================

class TestInternalM2MAuth:
    """Verifies that internal endpoints strictly enforce the M2M secret key."""

    def test_missing_m2m_key_rejected(self, client):
        resp = client.post("/api/internal/tenants/nastaghar/allocate", json={
            "business_name": "Nasta Ghar",
            "destination_url": "https://nastaghar.vrajaai.com/review",
            "product_type": "review_manager"
        })
        assert resp.status_code == 401
        assert "Missing" in resp.json()["detail"] or "header" in resp.json()["detail"]

    def test_invalid_m2m_key_rejected(self, client):
        resp = client.post(
            "/api/internal/tenants/nastaghar/allocate",
            json={
                "business_name": "Nasta Ghar",
                "destination_url": "https://nastaghar.vrajaai.com/review",
                "product_type": "review_manager"
            },
            headers={"X-Internal-Service-Key": "completely-invalid-secret-key"}
        )
        assert resp.status_code == 401
        assert "Invalid" in resp.json()["detail"]

    def test_human_jwt_bearer_token_rejected(self, client):
        resp = client.post(
            "/api/internal/tenants/nastaghar/allocate",
            json={
                "business_name": "Nasta Ghar",
                "destination_url": "https://nastaghar.vrajaai.com/review",
                "product_type": "review_manager"
            },
            headers={"Authorization": "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.invalid"}
        )
        assert resp.status_code == 401

    def test_m2m_disabled_returns_403(self, client, monkeypatch):
        settings = get_settings()
        monkeypatch.setattr(settings, "INTERNAL_SERVICE_ENABLED", False)

        resp = client.post(
            "/api/internal/tenants/nastaghar/allocate",
            json={
                "business_name": "Nasta Ghar",
                "destination_url": "https://nastaghar.vrajaai.com/review",
                "product_type": "review_manager"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        assert resp.status_code == 403
        assert "disabled" in resp.json()["detail"].lower()

    def test_unconfigured_secret_returns_503(self, client, monkeypatch):
        settings = get_settings()
        monkeypatch.setattr(settings, "INTERNAL_SERVICE_KEY", "")

        resp = client.post(
            "/api/internal/tenants/nastaghar/allocate",
            json={
                "business_name": "Nasta Ghar",
                "destination_url": "https://nastaghar.vrajaai.com/review",
                "product_type": "review_manager"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        assert resp.status_code == 503
        assert "unconfigured" in resp.json()["detail"].lower()


# ============================================================================
# 2. DESTINATION VALIDATION TESTS
# ============================================================================

class TestDestinationValidation:
    """Verifies that tenant destination URLs strictly adhere to VRAJA AI architectural rules."""

    def test_valid_review_destination(self, client, populated_inventory):
        resp = client.post(
            "/api/internal/tenants/nastaghar/allocate",
            json={
                "business_name": "Nasta Ghar",
                "destination_url": "https://nastaghar.vrajaai.com/review?table=Table+1",
                "product_type": "review_manager",
                "table_number": "Table 1"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        assert resp.status_code == 200
        assert resp.json()["destination_url"] == "https://nastaghar.vrajaai.com/review?table=Table+1"

    def test_valid_card_destination(self, client, populated_inventory):
        resp = client.post(
            "/api/internal/tenants/stargym/allocate",
            json={
                "business_name": "Star Gym",
                "destination_url": "https://stargym.vrajaai.com/card",
                "product_type": "digital_card"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        assert resp.status_code == 200
        assert resp.json()["product_type"] == "digital_card"

    def test_valid_lvh_me_local_subdomain(self, client, populated_inventory):
        resp = client.post(
            "/api/internal/tenants/nastaghar/allocate",
            json={
                "business_name": "Nasta Ghar",
                "destination_url": "http://nastaghar.lvh.me/review",
                "product_type": "review_manager"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        assert resp.status_code == 200

    def test_wrong_product_path_rejected(self, client, populated_inventory):
        resp = client.post(
            "/api/internal/tenants/nastaghar/allocate",
            json={
                "business_name": "Nasta Ghar",
                "destination_url": "https://nastaghar.vrajaai.com/card",
                "product_type": "review_manager"  # Review manager cannot point to /card
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        assert resp.status_code == 422
        assert "review" in resp.json()["detail"].lower()

    def test_unwhitelisted_domain_rejected(self, client, populated_inventory):
        resp = client.post(
            "/api/internal/tenants/nastaghar/allocate",
            json={
                "business_name": "Nasta Ghar",
                "destination_url": "https://nastaghar.malicious-site.com/review",
                "product_type": "review_manager"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        assert resp.status_code == 422
        assert "not in allowed domain whitelist" in resp.json()["detail"]

    def test_non_https_on_production_domain_rejected(self, client, populated_inventory):
        resp = client.post(
            "/api/internal/tenants/nastaghar/allocate",
            json={
                "business_name": "Nasta Ghar",
                "destination_url": "http://nastaghar.vrajaai.com/review",
                "product_type": "review_manager"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        assert resp.status_code == 422
        assert "https" in resp.json()["detail"].lower() and "required" in resp.json()["detail"].lower()

    def test_reserved_subdomain_rejected(self, client, populated_inventory):
        for reserved in ["admin", "api", "auth", "m2m", "root", "portal"]:
            resp = client.post(
                "/api/internal/tenants/test/allocate",
                json={
                    "business_name": "Test",
                    "destination_url": f"https://{reserved}.vrajaai.com/review",
                    "product_type": "review_manager"
                },
                headers={"X-Internal-Service-Key": TEST_M2M_KEY}
            )
            assert resp.status_code == 422
            assert "reserved" in resp.json()["detail"].lower()

    def test_ssrf_and_ip_literals_rejected(self, client, populated_inventory):
        for evil_url in [
            "http://169.254.169.254/review",
            "http://127.0.0.1/review",
            "http://10.0.0.1/review",
            "http://192.168.1.1/review",
            "https://user:pass@nastaghar.vrajaai.com/review",
            "https://nastaghar.vrajaai.com/review/../admin",
        ]:
            resp = client.post(
                "/api/internal/tenants/nastaghar/allocate",
                json={
                    "business_name": "Nasta Ghar",
                    "destination_url": evil_url,
                    "product_type": "review_manager"
                },
                headers={"X-Internal-Service-Key": TEST_M2M_KEY}
            )
            assert resp.status_code == 422, f"Expected 422 for {evil_url}, got {resp.status_code}"


# ============================================================================
# 3. INVENTORY ALLOCATION & IDEMPOTENCY TESTS
# ============================================================================

class TestInternalAllocation:
    """Verifies automated inventory selection, atomic state transition, and idempotency."""

    def test_successful_allocation_from_inventory(self, client, populated_inventory, test_db_session):
        resp = client.post(
            "/api/internal/tenants/nastaghar/allocate",
            json={
                "business_name": "Nasta Ghar Restaurant",
                "destination_url": "https://nastaghar.vrajaai.com/review?table=Table+1",
                "product_type": "review_manager",
                "table_number": "Table 1",
                "notes": "Automated VRAJA AI M2M allocation"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["qr_id"] == "QR-000101"  # First available UNASSIGNED
        assert data["status"] == "active"
        assert data["tenant_id"] == "nastaghar"
        assert data["product_type"] == "review_manager"
        assert data["table_number"] == "Table 1"
        assert "/q/tok101abc101" in data["redirect_url"]

        # Verify DB state directly
        session, _ = test_db_session
        qr = session.query(QRCode).filter(QRCode.qr_id == "QR-000101").first()
        assert qr.status == QRStatus.ACTIVE
        assert qr.current_tenant_id == "nastaghar"
        assert qr.current_destination == "https://nastaghar.vrajaai.com/review?table=Table+1"

        # Verify Audit Log
        audit = session.query(AuditLog).filter(
            AuditLog.entity_id == qr.id,
            AuditLog.action == "internal_allocate"
        ).first()
        assert audit is not None
        assert "internal_service" in audit.details

    def test_idempotent_replay_with_identical_payload(self, client, populated_inventory):
        payload = {
            "business_name": "Nasta Ghar Restaurant",
            "destination_url": "https://nastaghar.vrajaai.com/review?table=Table+2",
            "product_type": "review_manager",
            "table_number": "Table 2"
        }
        # First call
        resp1 = client.post(
            "/api/internal/tenants/nastaghar/allocate",
            json=payload,
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        assert resp1.status_code == 200
        qr_id_1 = resp1.json()["qr_id"]

        # Replay with identical payload
        resp2 = client.post(
            "/api/internal/tenants/nastaghar/allocate",
            json=payload,
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        assert resp2.status_code == 200
        qr_id_2 = resp2.json()["qr_id"]

        # Must return the same QR code without allocating another one
        assert qr_id_1 == qr_id_2

    def test_active_assignment_conflict_different_destination(self, client, populated_inventory):
        # First allocate Table 3
        resp1 = client.post(
            "/api/internal/tenants/nastaghar/allocate",
            json={
                "business_name": "Nasta Ghar Restaurant",
                "destination_url": "https://nastaghar.vrajaai.com/review?table=Table+3",
                "product_type": "review_manager",
                "table_number": "Table 3"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        assert resp1.status_code == 200

        # Attempt to allocate same Table 3 with conflicting destination
        resp2 = client.post(
            "/api/internal/tenants/nastaghar/allocate",
            json={
                "business_name": "Nasta Ghar Restaurant",
                "destination_url": "https://nastaghar.vrajaai.com/review?table=Table+3&conflict=1",
                "product_type": "review_manager",
                "table_number": "Table 3"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        assert resp2.status_code == 409
        assert "already assigned" in resp2.json()["detail"].lower()

    def test_inventory_exhaustion_returns_409(self, client, test_db_session):
        # Empty inventory database (no UNASSIGNED QRs)
        resp = client.post(
            "/api/internal/tenants/newcafe/allocate",
            json={
                "business_name": "New Cafe",
                "destination_url": "https://newcafe.vrajaai.com/card",
                "product_type": "digital_card"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        assert resp.status_code == 409
        assert "no unassigned qr codes available" in resp.json()["detail"].lower()


# ============================================================================
# 4. TENANT ISOLATION TESTS
# ============================================================================

class TestTenantIsolation:
    """Verifies strict tenant boundary enforcement across all M2M operations."""

    def test_tenant_cannot_query_other_tenant_qrs(self, client, populated_inventory):
        # Allocate one QR to Tenant A
        client.post(
            "/api/internal/tenants/tenant_a/allocate",
            json={
                "business_name": "Tenant A Corp",
                "destination_url": "https://tenant-a.vrajaai.com/card",
                "product_type": "digital_card"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )

        # Allocate one QR to Tenant B
        client.post(
            "/api/internal/tenants/tenant_b/allocate",
            json={
                "business_name": "Tenant B LLC",
                "destination_url": "https://tenant-b.vrajaai.com/card",
                "product_type": "digital_card"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )

        # Query Tenant A
        resp_a = client.get("/api/internal/tenants/tenant_a/qrs", headers={"X-Internal-Service-Key": TEST_M2M_KEY})
        assert resp_a.status_code == 200
        items_a = resp_a.json()["items"]
        assert len(items_a) == 1
        assert items_a[0]["tenant_id"] == "tenant_a"

        # Query Tenant B
        resp_b = client.get("/api/internal/tenants/tenant_b/qrs", headers={"X-Internal-Service-Key": TEST_M2M_KEY})
        assert resp_b.status_code == 200
        items_b = resp_b.json()["items"]
        assert len(items_b) == 1
        assert items_b[0]["tenant_id"] == "tenant_b"

    def test_tenant_cannot_deactivate_other_tenant_qr(self, client, populated_inventory):
        # Allocate QR to Tenant A
        resp_a = client.post(
            "/api/internal/tenants/tenant_a/allocate",
            json={
                "business_name": "Tenant A Corp",
                "destination_url": "https://tenant-a.vrajaai.com/card",
                "product_type": "digital_card"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        qr_id_a = resp_a.json()["qr_id"]

        # Tenant B tries to deactivate Tenant A's QR
        resp_cross = client.post(
            "/api/internal/tenants/tenant_b/deactivate",
            json={"qr_id": qr_id_a},
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        assert resp_cross.status_code in [403, 404]
        detail_msg = resp_cross.json()["detail"].lower()
        assert "does not belong to tenant" in detail_msg or "not assigned to tenant" in detail_msg

    def test_tenant_cannot_reassign_other_tenant_qr(self, client, populated_inventory):
        # Allocate QR to Tenant A
        resp_a = client.post(
            "/api/internal/tenants/tenant_a/allocate",
            json={
                "business_name": "Tenant A Corp",
                "destination_url": "https://tenant-a.vrajaai.com/card",
                "product_type": "digital_card"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        qr_id_a = resp_a.json()["qr_id"]

        # Tenant B tries to reassign Tenant A's QR
        resp_cross = client.post(
            "/api/internal/tenants/tenant_b/reassign",
            json={
                "qr_id": qr_id_a,
                "new_destination_url": "https://tenant-b.vrajaai.com/card"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        assert resp_cross.status_code in [403, 404]
        detail_msg = resp_cross.json()["detail"].lower()
        assert "does not belong to tenant" in detail_msg or "not assigned to tenant" in detail_msg

    def test_tenant_cannot_stream_other_tenant_qr_asset(self, client, populated_inventory):
        # Allocate QR to Tenant A
        resp_a = client.post(
            "/api/internal/tenants/tenant_a/allocate",
            json={
                "business_name": "Tenant A Corp",
                "destination_url": "https://tenant-a.vrajaai.com/card",
                "product_type": "digital_card"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        qr_id_a = resp_a.json()["qr_id"]

        # Tenant B requests asset for Tenant A's QR ID
        resp_cross = client.get(
            f"/api/internal/tenants/tenant_b/qrs/{qr_id_a}/asset",
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        assert resp_cross.status_code in [403, 404]


# ============================================================================
# 5. LIFECYCLE & DEACTIVATION TESTS
# ============================================================================

class TestLifecycleAndDeactivation:
    """Verifies deactivation, reassignment, and state integrity across the QR lifecycle."""

    def test_single_qr_deactivation(self, client, populated_inventory, test_db_session):
        # Allocate
        alloc_resp = client.post(
            "/api/internal/tenants/nastaghar/allocate",
            json={
                "business_name": "Nasta Ghar",
                "destination_url": "https://nastaghar.vrajaai.com/review?table=Table+5",
                "product_type": "review_manager",
                "table_number": "Table 5"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        qr_id = alloc_resp.json()["qr_id"]

        # Deactivate
        deact_resp = client.post(
            "/api/internal/tenants/nastaghar/deactivate",
            json={"qr_id": qr_id, "reason": "Table 5 renovated"},
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        assert deact_resp.status_code == 200
        data = deact_resp.json()
        assert data["deactivated_count"] == 1
        assert qr_id in data["deactivated_qr_ids"]

        # Verify DB: status is DISABLED, assignment preserved
        session, _ = test_db_session
        qr = session.query(QRCode).filter(QRCode.qr_id == qr_id).first()
        assert qr.status == QRStatus.DISABLED

        assignment = session.query(QRAssignment).filter(
            QRAssignment.qr_code_id == qr.id,
            QRAssignment.tenant_id == "nastaghar"
        ).first()
        assert assignment is not None
        assert assignment.destination_url == "https://nastaghar.vrajaai.com/review?table=Table+5"

        # Verify Audit Log
        audit = session.query(AuditLog).filter(
            AuditLog.entity_id == qr.id,
            AuditLog.action == "internal_deactivate"
        ).first()
        assert audit is not None

    def test_reassignment_with_audit_trail(self, client, populated_inventory, test_db_session):
        # 1. Allocate initial destination
        alloc_resp = client.post(
            "/api/internal/tenants/nastaghar/allocate",
            json={
                "business_name": "Nasta Ghar",
                "destination_url": "https://nastaghar.vrajaai.com/review?table=Table+6",
                "product_type": "review_manager",
                "table_number": "Table 6"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        qr_id = alloc_resp.json()["qr_id"]

        # 2. Reassign to new destination URL
        reassign_resp = client.post(
            "/api/internal/tenants/nastaghar/reassign",
            json={
                "qr_id": qr_id,
                "new_destination_url": "https://nastaghar.vrajaai.com/review?table=Table+6+VIP",
                "table_number": "Table 6 VIP",
                "notes": "Upgraded table to VIP area"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        assert reassign_resp.status_code == 200
        reassign_data = reassign_resp.json()
        assert reassign_data["destination_url"] == "https://nastaghar.vrajaai.com/review?table=Table+6+VIP"
        assert reassign_data["table_number"] == "Table 6 VIP"

        # Verify DB: exactly 1 active assignment and 1 archived assignment
        session, _ = test_db_session
        qr = session.query(QRCode).filter(QRCode.qr_id == qr_id).first()
        assignments = session.query(QRAssignment).filter(QRAssignment.qr_code_id == qr.id).all()
        assert len(assignments) == 2

        active_asgn = [a for a in assignments if a.is_active]
        inactive_asgn = [a for a in assignments if not a.is_active]
        assert len(active_asgn) == 1
        assert len(inactive_asgn) == 1
        assert active_asgn[0].destination_url == "https://nastaghar.vrajaai.com/review?table=Table+6+VIP"
        assert inactive_asgn[0].destination_url == "https://nastaghar.vrajaai.com/review?table=Table+6"

        # Verify QRCode updated
        qr = session.query(QRCode).filter(QRCode.qr_id == qr_id).first()
        assert qr.current_destination == "https://nastaghar.vrajaai.com/review?table=Table+6+VIP"
        assert qr.status == QRStatus.ACTIVE

    def test_retired_qr_cannot_be_reassigned(self, client, populated_inventory):
        # QR-000105 is RETIRED in populated_inventory
        resp = client.post(
            "/api/internal/tenants/old_tenant/reassign",
            json={
                "qr_id": "QR-000105",
                "new_destination_url": "https://old-tenant.vrajaai.com/card"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        assert resp.status_code == 400
        assert "retired" in resp.json()["detail"].lower()


# ============================================================================
# 6. DIGITAL CARD ASSET STREAMING & REDIRECT GATEWAY TESTS
# ============================================================================

class TestDigitalCardAssetAndGateway:
    """Verifies dynamic QR image streaming and end-to-end redirect resolution."""

    def test_stream_card_qr_asset_png(self, client, populated_inventory):
        # Allocate digital card QR for stargym
        client.post(
            "/api/internal/tenants/stargym/allocate",
            json={
                "business_name": "Star Gym",
                "destination_url": "https://stargym.vrajaai.com/card",
                "product_type": "digital_card"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )

        # Retrieve card asset
        resp = client.get(
            "/api/internal/tenants/stargym/card-qr-asset",
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "image/png"

        # Verify PNG Magic Bytes: \x89PNG\r\n\x1a\n
        content = resp.content
        assert content.startswith(b"\x89PNG\r\n\x1a\n"), "Response is not a valid PNG binary"
        assert len(content) > 500  # Reasonable size for a high-res QR code

    def test_missing_card_asset_returns_404(self, client):
        resp = client.get(
            "/api/internal/tenants/nonexistent_gym/card-qr-asset",
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        assert resp.status_code == 404
        assert "no active digital card qr" in resp.json()["detail"].lower()

    def test_scan_gateway_end_to_end_redirect(self, client, populated_inventory, test_db_session):
        # 1. Allocate QR
        alloc_resp = client.post(
            "/api/internal/tenants/nastaghar/allocate",
            json={
                "business_name": "Nasta Ghar Restaurant",
                "destination_url": "https://nastaghar.vrajaai.com/review?table=Table+10",
                "product_type": "review_manager",
                "table_number": "Table 10"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        token = alloc_resp.json()["token"]

        # 2. Simulate consumer scan of /q/{token}
        scan_resp = client.get(f"/q/{token}", follow_redirects=False)
        assert scan_resp.status_code == 302
        assert scan_resp.headers["location"] == "https://nastaghar.vrajaai.com/review?table=Table+10"


# ============================================================================
# 7. STAGE 2B.1 SECURITY REMEDIATION TESTS (SEC-01, SEC-02, SEC-03)
# ============================================================================

class TestStage2B1SecurityRemediation:
    """Verifies SEC-01 (tenant binding), SEC-02 (subdomain level), and SEC-03 (prod config)."""

    # --- SEC-01: Tenant Destination Binding ---

    def test_sec01_allocation_rejects_cross_tenant_destination(self, client, populated_inventory):
        """Cross-tenant destination allocation must fail with 422."""
        # Tenant stargym requesting nastaghar destination
        resp1 = client.post(
            "/api/internal/tenants/stargym/allocate",
            json={
                "business_name": "Star Gym",
                "destination_url": "https://nastaghar.vrajaai.com/review",
                "product_type": "review_manager"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        assert resp1.status_code == 422
        assert "cross-tenant" in resp1.json()["detail"].lower()

        # Tenant nastaghar requesting stargym destination
        resp2 = client.post(
            "/api/internal/tenants/nastaghar/allocate",
            json={
                "business_name": "Nasta Ghar",
                "destination_url": "https://stargym.vrajaai.com/review",
                "product_type": "review_manager"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        assert resp2.status_code == 422
        assert "cross-tenant" in resp2.json()["detail"].lower()

    def test_sec01_reassignment_rejects_cross_tenant_destination(self, client, populated_inventory):
        """Cross-tenant destination reassignment must fail with 422."""
        # 1. Allocate valid initial QR to stargym
        alloc_resp = client.post(
            "/api/internal/tenants/stargym/allocate",
            json={
                "business_name": "Star Gym",
                "destination_url": "https://stargym.vrajaai.com/card",
                "product_type": "digital_card"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        assert alloc_resp.status_code == 200
        qr_id = alloc_resp.json()["qr_id"]

        # 2. Attempt to reassign to nastaghar destination
        reassign_resp = client.post(
            "/api/internal/tenants/stargym/reassign",
            json={
                "qr_id": qr_id,
                "new_destination_url": "https://nastaghar.vrajaai.com/card"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        assert reassign_resp.status_code == 422
        assert "cross-tenant" in reassign_resp.json()["detail"].lower()

    def test_sec01_underscore_normalization_handled(self, client, populated_inventory):
        """Database tenant IDs with underscores safely map to DNS slugs (hyphen or collapsed)."""
        # Tenant nasta_ghar with nasta-ghar DNS slug
        resp1 = client.post(
            "/api/internal/tenants/nasta_ghar/allocate",
            json={
                "business_name": "Nasta Ghar",
                "destination_url": "https://nasta-ghar.vrajaai.com/review?table=Table+1",
                "product_type": "review_manager",
                "table_number": "Table 1"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        assert resp1.status_code == 200

        # Tenant nasta_ghar with nastaghar collapsed slug
        resp2 = client.post(
            "/api/internal/tenants/nasta_ghar/allocate",
            json={
                "business_name": "Nasta Ghar",
                "destination_url": "https://nastaghar.vrajaai.com/review?table=Table+2",
                "product_type": "review_manager",
                "table_number": "Table 2"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        assert resp2.status_code == 200

    def test_sec01_ambiguous_normalization_rejected(self, client, populated_inventory):
        """Dissimilar tenant IDs cannot masquerade as another tenant."""
        resp = client.post(
            "/api/internal/tenants/stargym_plus/allocate",
            json={
                "business_name": "Star Gym",
                "destination_url": "https://stargym.vrajaai.com/card",
                "product_type": "digital_card"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        assert resp.status_code == 422
        assert "cross-tenant" in resp.json()["detail"].lower()

    # --- SEC-02: Multi-Level Subdomains Rejected ---

    def test_sec02_multi_level_subdomains_rejected(self, client, populated_inventory):
        """Multi-level subdomains (sub.tenant.domain and a.b.c.domain) must return 422."""
        for evil_host in [
            "https://sub.nastaghar.vrajaai.com/review",
            "https://a.b.vrajaai.com/review",
            "https://a.b.c.vrajaai.com/review",
        ]:
            resp = client.post(
                "/api/internal/tenants/nastaghar/allocate",
                json={
                    "business_name": "Nasta Ghar",
                    "destination_url": evil_host,
                    "product_type": "review_manager"
                },
                headers={"X-Internal-Service-Key": TEST_M2M_KEY}
            )
            assert resp.status_code == 422, f"Expected 422 for {evil_host}, got {resp.status_code}"
            assert "multi-level" in resp.json()["detail"].lower() or "subdomain" in resp.json()["detail"].lower()

    def test_sec02_single_level_subdomain_accepted(self, client, populated_inventory):
        """Single-level tenant subdomains are accepted."""
        resp = client.post(
            "/api/internal/tenants/nastaghar/allocate",
            json={
                "business_name": "Nasta Ghar",
                "destination_url": "https://nastaghar.vrajaai.com/review",
                "product_type": "review_manager"
            },
            headers={"X-Internal-Service-Key": TEST_M2M_KEY}
        )
        assert resp.status_code == 200

    # --- SEC-03: Production Config Validation ---

    def test_sec03_production_rejects_empty_m2m_key(self):
        """validate_production_config() must raise ValueError if M2M enabled and key is empty."""
        from app.config import Settings
        s = Settings(
            ENVIRONMENT="production",
            SECRET_KEY="secure-production-secret-key-32chars-min",
            INTERNAL_SERVICE_ENABLED=True,
            INTERNAL_SERVICE_KEY=""
        )
        with pytest.raises(ValueError, match="INTERNAL_SERVICE_KEY must be configured"):
            s.validate_production_config()

    def test_sec03_production_rejects_default_test_m2m_key(self):
        """validate_production_config() must raise ValueError if M2M enabled and key is default test key."""
        from app.config import Settings
        s = Settings(
            ENVIRONMENT="production",
            SECRET_KEY="secure-production-secret-key-32chars-min",
            INTERNAL_SERVICE_ENABLED=True,
            INTERNAL_SERVICE_KEY="test-internal-service-key-for-m2m-integration-32chars"
        )
        with pytest.raises(ValueError, match="Default development INTERNAL_SERVICE_KEY detected in production"):
            s.validate_production_config()

    def test_sec03_production_accepts_proper_custom_m2m_key(self):
        """validate_production_config() succeeds with valid custom key in production."""
        from app.config import Settings
        s = Settings(
            ENVIRONMENT="production",
            SECRET_KEY="secure-production-secret-key-32chars-min",
            INTERNAL_SERVICE_ENABLED=True,
            INTERNAL_SERVICE_KEY="production-high-entropy-secret-key-value-999"
        )
        # Should not raise
        s.validate_production_config()

    def test_sec03_production_preserves_disabled_m2m_policy(self):
        """validate_production_config() succeeds if M2M is disabled in production without key."""
        from app.config import Settings
        s = Settings(
            ENVIRONMENT="production",
            SECRET_KEY="secure-production-secret-key-32chars-min",
            INTERNAL_SERVICE_ENABLED=False,
            INTERNAL_SERVICE_KEY=""
        )
        s.validate_production_config()

    def test_sec03_development_preserves_default_key_policy(self):
        """validate_production_config() passes in development even with default test key."""
        from app.config import Settings
        s = Settings(
            ENVIRONMENT="development",
            SECRET_KEY="dev-secret-key-change-in-production-use-openssl-rand-hex-32",
            INTERNAL_SERVICE_ENABLED=True,
            INTERNAL_SERVICE_KEY="test-internal-service-key-for-m2m-integration-32chars"
        )
        s.validate_production_config()
