"""
VRAJA AI QR System Integration — Phase 1 Schema Migration & Rollback Tool.

Applies backward-compatible multi-tenant schema additions:
  - Table qr_assignments:
      - tenant_id (VARCHAR(100), nullable, indexed)
      - product_type (VARCHAR(50), nullable, default 'review_manager')
      - table_number (VARCHAR(50), nullable)
      - Composite index ix_qr_assignments_tenant_active (tenant_id, is_active)
  - Table qr_codes:
      - current_tenant_id (VARCHAR(100), nullable, indexed)

Provides safe rollback reversing these changes.
"""

import sys
import sqlite3
import argparse
from sqlalchemy import create_engine, text
from app.config import get_settings


def apply_phase1_migration(conn_or_engine):
    """Apply Phase 1 forward migration safely and idempotently."""
    if hasattr(conn_or_engine, "connect"):
        with conn_or_engine.connect() as conn:
            _apply_on_connection(conn)
    elif hasattr(conn_or_engine, "execute"):
        _apply_on_connection(conn_or_engine)
    else:
        raise ValueError(f"Unsupported connection or engine type: {type(conn_or_engine)}")


def _apply_on_connection(conn):
    # Determine columns in qr_assignments
    cols = [r[1] for r in conn.execute(text("PRAGMA table_info(qr_assignments)"))]
    if "tenant_id" not in cols:
        conn.execute(text("ALTER TABLE qr_assignments ADD COLUMN tenant_id VARCHAR(100)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_qr_assignments_tenant_id ON qr_assignments (tenant_id)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_qr_assignments_tenant_active ON qr_assignments (tenant_id, is_active)"))
    if "product_type" not in cols:
        conn.execute(text("ALTER TABLE qr_assignments ADD COLUMN product_type VARCHAR(50) DEFAULT 'review_manager'"))
    if "table_number" not in cols:
        conn.execute(text("ALTER TABLE qr_assignments ADD COLUMN table_number VARCHAR(50)"))

    # Determine columns in qr_codes
    qr_cols = [r[1] for r in conn.execute(text("PRAGMA table_info(qr_codes)"))]
    if "current_tenant_id" not in qr_cols:
        conn.execute(text("ALTER TABLE qr_codes ADD COLUMN current_tenant_id VARCHAR(100)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_qr_codes_current_tenant_id ON qr_codes (current_tenant_id)"))

    if hasattr(conn, "commit"):
        conn.commit()


def rollback_phase1_migration(conn_or_engine):
    """Revert Phase 1 schema changes safely."""
    if hasattr(conn_or_engine, "connect"):
        with conn_or_engine.connect() as conn:
            _rollback_on_connection(conn)
    elif hasattr(conn_or_engine, "execute"):
        _rollback_on_connection(conn_or_engine)
    else:
        raise ValueError(f"Unsupported connection or engine type: {type(conn_or_engine)}")


def _rollback_on_connection(conn):
    # Drop indices first
    conn.execute(text("DROP INDEX IF EXISTS ix_qr_assignments_tenant_id"))
    conn.execute(text("DROP INDEX IF EXISTS ix_qr_assignments_tenant_active"))
    conn.execute(text("DROP INDEX IF EXISTS ix_qr_codes_current_tenant_id"))

    # Try native SQLite ALTER TABLE DROP COLUMN (supported in SQLite 3.35.0+)
    try:
        assignment_cols = [r[1] for r in conn.execute(text("PRAGMA table_info(qr_assignments)"))]
        if "tenant_id" in assignment_cols:
            conn.execute(text("ALTER TABLE qr_assignments DROP COLUMN tenant_id"))
        if "product_type" in assignment_cols:
            conn.execute(text("ALTER TABLE qr_assignments DROP COLUMN product_type"))
        if "table_number" in assignment_cols:
            conn.execute(text("ALTER TABLE qr_assignments DROP COLUMN table_number"))

        qr_cols = [r[1] for r in conn.execute(text("PRAGMA table_info(qr_codes)"))]
        if "current_tenant_id" in qr_cols:
            conn.execute(text("ALTER TABLE qr_codes DROP COLUMN current_tenant_id"))

        if hasattr(conn, "commit"):
            conn.commit()
    except Exception as e:
        # Fallback table rebuild if DROP COLUMN is unsupported on older SQLite
        print(f"Native DROP COLUMN failed ({e}); performing table rebuild fallback...")
        _rebuild_table_rollback(conn)


def _rebuild_table_rollback(conn):
    # Rebuild qr_assignments without tenant_id, product_type, table_number
    conn.execute(text("""
        CREATE TABLE qr_assignments_old AS 
        SELECT id, qr_code_id, business_name, destination_url, notes, is_active, 
               assigned_by, assigned_at, deactivated_at, deactivated_by, expiry_date 
        FROM qr_assignments;
    """))
    conn.execute(text("DROP TABLE qr_assignments;"))
    conn.execute(text("""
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
    """))
    conn.execute(text("""
        INSERT INTO qr_assignments 
        SELECT id, qr_code_id, business_name, destination_url, notes, is_active, 
               assigned_by, assigned_at, deactivated_at, deactivated_by, expiry_date 
        FROM qr_assignments_old;
    """))
    conn.execute(text("DROP TABLE qr_assignments_old;"))
    conn.execute(text("CREATE UNIQUE INDEX ix_qr_assignments_active ON qr_assignments (qr_code_id, is_active) WHERE is_active = 1;"))

    # Rebuild qr_codes without current_tenant_id
    conn.execute(text("""
        CREATE TABLE qr_codes_old AS 
        SELECT id, qr_id, token, status, created_at, updated_at, current_destination, current_business_name 
        FROM qr_codes;
    """))
    conn.execute(text("DROP TABLE qr_codes;"))
    conn.execute(text("""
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
    """))
    conn.execute(text("""
        INSERT INTO qr_codes 
        SELECT id, qr_id, token, status, created_at, updated_at, current_destination, current_business_name 
        FROM qr_codes_old;
    """))
    conn.execute(text("DROP TABLE qr_codes_old;"))
    conn.execute(text("CREATE INDEX ix_qr_codes_status_created ON qr_codes (status, created_at);"))

    if hasattr(conn, "commit"):
        conn.commit()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Phase 1 Migration / Rollback Tool")
    parser.add_argument("--apply", action="store_true", help="Apply Phase 1 migration")
    parser.add_argument("--rollback", action="store_true", help="Rollback Phase 1 migration")
    parser.add_argument("--db-url", type=str, default=None, help="Database URL (defaults to app config)")

    args = parser.parse_args()
    settings = get_settings()
    db_url = args.db_url or settings.DATABASE_URL
    engine = create_engine(db_url, connect_args={"check_same_thread": False} if db_url.startswith("sqlite") else {})

    if args.apply:
        print(f"Applying Phase 1 migration on {db_url}...")
        apply_phase1_migration(engine)
        print("Phase 1 migration applied successfully.")
    elif args.rollback:
        print(f"Rolling back Phase 1 migration on {db_url}...")
        rollback_phase1_migration(engine)
        print("Phase 1 rollback executed successfully.")
    else:
        parser.print_help()
