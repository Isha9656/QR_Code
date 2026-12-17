"""
Tests for VRAJA AI Integration — Phase 1 QR System Schema Enhancement.

Verifies:
1. Backward compatibility: existing QR records and legacy assignments function identically.
2. Safe schema migration on clean and existing populated databases.
3. Multi-tenant assignment lifecycle: tenant_id, product_type, table_number storage.
4. Denormalized current_tenant_id on QRCode for O(1) tenant lookup.
5. Deactivate, reactivate, and retire behavior preserving/clearing tenant pointers.
6. Reversibility & rollback safety without data loss.
"""

import os
import sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
os.environ["TESTING"] = "1"
import pytest
import sqlite3
import shutil
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from app.database import Base, init_db
from app.models import QRCode, QRAssignment, QRStatus, User, UserRole
from app.auth import hash_password
from app.migrations.phase1_migration_rollback import apply_phase1_migration, rollback_phase1_migration
from fastapi.testclient import TestClient
from app.main import app
from app.database import get_db


def test_phase1_schema_migration_clean_db(tmp_path):
    """Test schema creation on a clean database creates all Phase 1 fields and indices."""
    db_file = str(tmp_path / "clean_phase1_test.db")
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    
    # Run Base.metadata.create_all
    Base.metadata.create_all(bind=engine)
    
    conn = sqlite3.connect(db_file)
    cur = conn.cursor()
    
    # Verify qr_assignments columns
    assignment_cols = [r[1] for r in cur.execute("PRAGMA table_info(qr_assignments)").fetchall()]
    assert "tenant_id" in assignment_cols, "tenant_id missing from qr_assignments"
    assert "product_type" in assignment_cols, "product_type missing from qr_assignments"
    assert "table_number" in assignment_cols, "table_number missing from qr_assignments"
    
    # Verify qr_codes columns
    qr_cols = [r[1] for r in cur.execute("PRAGMA table_info(qr_codes)").fetchall()]
    assert "current_tenant_id" in qr_cols, "current_tenant_id missing from qr_codes"
    
    # Verify indices
    indices = [r[1] for r in cur.execute("SELECT type, name FROM sqlite_master WHERE type='index'").fetchall()]
    assert "ix_qr_assignments_tenant_id" in indices or "ix_qr_assignments_tenant_active" in indices
    assert "ix_qr_codes_current_tenant_id" in indices
    
    conn.close()


def test_phase1_migration_on_populated_legacy_db(tmp_path):
    """Test migration on an existing populated database preserves all data and does not invent tenant ownership."""
    db_file = str(tmp_path / "legacy_populated.db")
    conn = sqlite3.connect(db_file)
    cur = conn.cursor()
    
    # Create pre-Phase 1 schema without the new columns
    cur.execute("""
    CREATE TABLE users (
        id INTEGER PRIMARY KEY,
        username VARCHAR(50) UNIQUE NOT NULL,
        password_hash VARCHAR(255) NOT NULL,
        display_name VARCHAR(100) NOT NULL,
        role VARCHAR(8) NOT NULL,
        is_active BOOLEAN NOT NULL DEFAULT 1,
        must_change_password BOOLEAN NOT NULL DEFAULT 0,
        created_at DATETIME NOT NULL,
        updated_at DATETIME
    );
    """)
    cur.execute("""
    CREATE TABLE qr_codes (
        id INTEGER PRIMARY KEY,
        qr_id VARCHAR(20) UNIQUE NOT NULL,
        token VARCHAR(64) UNIQUE NOT NULL,
        status VARCHAR(10) NOT NULL,
        created_at DATETIME NOT NULL,
        updated_at DATETIME,
        current_destination TEXT,
        current_business_name VARCHAR(200)
    );
    """)
    cur.execute("""
    CREATE TABLE qr_assignments (
        id INTEGER PRIMARY KEY,
        qr_code_id INTEGER NOT NULL REFERENCES qr_codes(id),
        business_name VARCHAR(200) NOT NULL,
        destination_url TEXT NOT NULL,
        notes TEXT,
        is_active BOOLEAN NOT NULL DEFAULT 1,
        assigned_by INTEGER NOT NULL REFERENCES users(id),
        assigned_at DATETIME NOT NULL,
        deactivated_at DATETIME,
        deactivated_by INTEGER REFERENCES users(id),
        expiry_date DATETIME
    );
    """)
    
    # Seed legacy data
    cur.execute("INSERT INTO users (id, username, password_hash, display_name, role, is_active, created_at) VALUES (1, 'admin', 'hash', 'Admin', 'admin', 1, '2026-11-01 12:00:00')")
    cur.execute("INSERT INTO qr_codes (id, qr_id, token, status, created_at, current_destination, current_business_name) VALUES (1, 'QR-000001', 'token_legacy_1', 'active', '2026-11-01 12:00:00', 'https://example.com/dest', 'Legacy Cafe')")
    cur.execute("INSERT INTO qr_assignments (id, qr_code_id, business_name, destination_url, is_active, assigned_by, assigned_at) VALUES (1, 1, 'Legacy Cafe', 'https://example.com/dest', 1, 1, '2026-11-01 12:00:00')")
    conn.commit()
    conn.close()
    
    # Apply Phase 1 migration
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    apply_phase1_migration(engine)
    
    # Verify post-migration state
    conn = sqlite3.connect(db_file)
    cur = conn.cursor()
    
    # 1. Existing row count intact
    assert cur.execute("SELECT count(*) FROM users").fetchone()[0] == 1
    assert cur.execute("SELECT count(*) FROM qr_codes").fetchone()[0] == 1
    assert cur.execute("SELECT count(*) FROM qr_assignments").fetchone()[0] == 1
    
    # 2. Existing tokens and destinations completely intact
    qr_row = cur.execute("SELECT qr_id, token, status, current_destination, current_business_name, current_tenant_id FROM qr_codes WHERE id=1").fetchone()
    assert qr_row[0] == "QR-000001"
    assert qr_row[1] == "token_legacy_1"
    assert qr_row[2] == "active"
    assert qr_row[3] == "https://example.com/dest"
    assert qr_row[4] == "Legacy Cafe"
    # Mandatory requirement: Existing records must NOT be silently assigned to tenants
    assert qr_row[5] is None, "Existing QR code was erroneously assigned a tenant_id"
    
    # 3. Existing assignment row tenant_id is NULL
    assign_row = cur.execute("SELECT business_name, destination_url, tenant_id, product_type, table_number FROM qr_assignments WHERE id=1").fetchone()
    assert assign_row[0] == "Legacy Cafe"
    assert assign_row[1] == "https://example.com/dest"
    assert assign_row[2] is None, "Existing assignment was erroneously assigned a tenant_id"
    
    conn.close()


def test_phase1_migration_rollback_and_reapply(tmp_path):
    """Test that Phase 1 migration can be safely rolled back and reapplied."""
    db_file = str(tmp_path / "rollback_test.db")
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    
    Base.metadata.create_all(bind=engine)
    
    # Insert a record with Phase 1 fields
    conn = sqlite3.connect(db_file)
    cur = conn.cursor()
    cur.execute("INSERT INTO qr_codes (id, qr_id, token, status, created_at, current_destination, current_business_name, current_tenant_id) VALUES (1, 'QR-000002', 'token_phase1', 'active', '2026-11-01 12:00:00', 'https://example.com', 'Test Biz', 'test_tenant')")
    conn.commit()
    conn.close()
    
    # Execute rollback
    rollback_phase1_migration(engine)
    
    # Verify columns were removed
    conn = sqlite3.connect(db_file)
    cur = conn.cursor()
    qr_cols = [r[1] for r in cur.execute("PRAGMA table_info(qr_codes)").fetchall()]
    assert "current_tenant_id" not in qr_cols, "current_tenant_id was not removed during rollback"
    
    # Data in pre-existing columns was preserved
    qr_row = cur.execute("SELECT qr_id, token, status FROM qr_codes WHERE id=1").fetchone()
    assert qr_row == ("QR-000002", "token_phase1", "active")
    conn.close()
    
    # Re-apply Phase 1 forward migration
    apply_phase1_migration(engine)
    
    conn = sqlite3.connect(db_file)
    cur = conn.cursor()
    qr_cols_after = [r[1] for r in cur.execute("PRAGMA table_info(qr_codes)").fetchall()]
    assert "current_tenant_id" in qr_cols_after, "current_tenant_id was not restored on re-apply"
    conn.close()


def test_phase1_assignment_lifecycle_api(tmp_path):
    """Test full API assignment lifecycle including multi-tenant metadata storage and updates."""
    db_file = str(tmp_path / "lifecycle_api_test.db")
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    apply_phase1_migration(engine)
    
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    
    # Seed admin and unassigned QR
    db = TestingSession()
    admin_user = User(
        username="admin_test",
        email="vajra.techworks@gmail.com",
        password_hash=hash_password("admin123"),
        display_name="Admin Tester",
        role=UserRole.ADMIN,
        is_active=True,
    )
    db.add(admin_user)
    
    qr1 = QRCode(
        qr_id="QR-000010",
        token="token_test_10",
        status=QRStatus.UNASSIGNED,
    )
    db.add(qr1)
    db.commit()
    db.close()
    
    def override_get_db():
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()
            
    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    
    # Login to obtain token
    login_resp = client.post("/api/auth/login", json={"username": "admin_test", "password": "admin123"})
    assert login_resp.status_code == 200, f"Login failed: {login_resp.text}"
    token = login_resp.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    
    # 1. Assign QR with VRAJA AI multi-tenant context
    assign_payload = {
        "business_name": "Nasta Ghar Restaurant",
        "destination_url": "https://app.vrajaai.com/b/nasta_ghar/review?table=Table+4",
        "tenant_id": "nasta_ghar",
        "product_type": "review_manager",
        "table_number": "Table 4",
        "notes": "Main Dining Hall Standee",
    }
    assign_resp = client.post("/api/qr/QR-000010/assign", json=assign_payload, headers=headers)
    assert assign_resp.status_code == 200, f"Assign failed: {assign_resp.text}"
    data = assign_resp.json()
    assert data["tenant_id"] == "nasta_ghar"
    assert data["product_type"] == "review_manager"
    assert data["table_number"] == "Table 4"
    assert data["business_name"] == "Nasta Ghar Restaurant"
    assert data["is_active"] is True
    
    # Check QRCode denormalized projection in DB
    db = TestingSession()
    qr_in_db = db.query(QRCode).filter(QRCode.qr_id == "QR-000010").first()
    assert qr_in_db.status == QRStatus.ACTIVE
    assert qr_in_db.current_destination == "https://app.vrajaai.com/b/nasta_ghar/review?table=Table+4"
    assert qr_in_db.current_tenant_id == "nasta_ghar"
    db.close()
    
    # 2. Reassign QR to another table / product
    reassign_payload = {
        "business_name": "Nasta Ghar Restaurant",
        "destination_url": "https://app.vrajaai.com/b/nasta_ghar/review?table=Table+9",
        "tenant_id": "nasta_ghar",
        "product_type": "review_manager",
        "table_number": "Table 9",
        "confirm_reassignment": True,
        "notes": "Moved to Outdoor Patio",
    }
    reassign_resp = client.post("/api/qr/QR-000010/reassign", json=reassign_payload, headers=headers)
    assert reassign_resp.status_code == 200, f"Reassign failed: {reassign_resp.text}"
    re_data = reassign_resp.json()
    assert re_data["table_number"] == "Table 9"
    assert re_data["tenant_id"] == "nasta_ghar"
    
    # Verify assignment history holds both records
    history_resp = client.get("/api/qr/QR-000010/history", headers=headers)
    assert history_resp.status_code == 200
    history = history_resp.json()["assignments"]
    assert len(history) == 2
    assert history[0]["table_number"] == "Table 9"
    assert history[0]["is_active"] is True
    assert history[1]["table_number"] == "Table 4"
    assert history[1]["is_active"] is False
    
    # 3. Deactivate QR (disabled)
    deact_resp = client.post("/api/qr/QR-000010/deactivate", headers=headers)
    assert deact_resp.status_code == 200
    
    db = TestingSession()
    qr_deact = db.query(QRCode).filter(QRCode.qr_id == "QR-000010").first()
    assert qr_deact.status == QRStatus.DISABLED
    # current_tenant_id must remain preserved for reactivation
    assert qr_deact.current_tenant_id == "nasta_ghar"
    db.close()
    
    # 4. Reactivate QR
    react_resp = client.post("/api/qr/QR-000010/reactivate", headers=headers)
    assert react_resp.status_code == 200
    
    db = TestingSession()
    qr_react = db.query(QRCode).filter(QRCode.qr_id == "QR-000010").first()
    assert qr_react.status == QRStatus.ACTIVE
    assert qr_react.current_tenant_id == "nasta_ghar"
    db.close()
    
    # 5. Query QR list filtered by tenant_id
    list_resp = client.get("/api/qr?tenant_id=nasta_ghar", headers=headers)
    assert list_resp.status_code == 200
    list_data = list_resp.json()
    assert list_data["total"] == 1
    assert list_data["items"][0]["current_tenant_id"] == "nasta_ghar"
    
    list_other = client.get("/api/qr?tenant_id=other_tenant", headers=headers)
    assert list_other.status_code == 200
    assert list_other.json()["total"] == 0
    
    # 6. Retire QR (terminal)
    retire_resp = client.post("/api/qr/QR-000010/retire", headers=headers)
    assert retire_resp.status_code == 200
    
    db = TestingSession()
    qr_retired = db.query(QRCode).filter(QRCode.qr_id == "QR-000010").first()
    assert qr_retired.status == QRStatus.RETIRED
    # Retired code must clear active tenant pointer
    assert qr_retired.current_tenant_id is None
    assert qr_retired.current_destination is None
    db.close()
    
    app.dependency_overrides.clear()
