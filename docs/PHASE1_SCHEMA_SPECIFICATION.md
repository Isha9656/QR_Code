# VRAJA AI — QR SYSTEM INTEGRATION: PHASE 1 SPECIFICATION & REPORT
**Document Reference:** `QR-INT-PHASE1-SCHEMA-SPEC`  
**Classification:** Architectural Specification & Test Report  
**Target Repository:** `https://github.com/Isha9656/QR_Code` (`/Volumes/D-Drive/Developer/QR system`)  
**Status:** Phase 1 Complete — Verified  

---

## 1. QR SCHEMA CHANGE SPECIFICATION

### 1.1 Architectural Rationale & Authoritative Model
In the standalone QR Management System:
1. **Physical Asset Tracking (`qr_codes`):** Represents unassigned, printed, or active physical standees. A physical code is initially unassigned and has no tenant binding.
2. **Authoritative Assignment Trail (`qr_assignments`):** Represents the historical and active allocation of a QR code to a specific destination and business.
3. **Denormalized Fast-Path Cache:** Just as `qr_codes` denormalizes `current_destination` and `current_business_name` to allow sub-millisecond public redirects at `/q/{token}` without SQL joins, `current_tenant_id` is denormalized on `qr_codes` for $O(1)$ indexed tenant-level querying.

### 1.2 Exact Schema Modifications

#### Table: `qr_assignments`
| Column Name | Type | Nullable | Default | Index | Description / Justification |
| :--- | :--- | :---: | :---: | :---: | :--- |
| `tenant_id` | `VARCHAR(100)` | Yes | `NULL` | Yes (`ix_qr_assignments_tenant_id`) | Canonical tenant identifier matching VRAJA AI `tenants.id` (e.g. `'nasta_ghar'`). |
| `product_type` | `VARCHAR(50)` | Yes | `'review_manager'` | No | Identifies product category (`'review_manager'` for Product A, `'digital_card'` for Product B). |
| `table_number` | `VARCHAR(50)` | Yes | `NULL` | No | Optional table/zone identifier for hospitality dining tables (e.g. `'Table 4'`, `'Patio 2'`). |

*Compound Index Added:*
```sql
CREATE INDEX ix_qr_assignments_tenant_active ON qr_assignments (tenant_id, is_active);
```

#### Table: `qr_codes`
| Column Name | Type | Nullable | Default | Index | Description / Justification |
| :--- | :--- | :---: | :---: | :---: | :--- |
| `current_tenant_id` | `VARCHAR(100)` | Yes | `NULL` | Yes (`ix_qr_codes_current_tenant_id`) | Denormalized projection of the active assignment's `tenant_id`. Allows $O(1)$ retrieval of all active QR codes for a given tenant without table joins. |

*Index Added:*
```sql
CREATE INDEX ix_qr_codes_current_tenant_id ON qr_codes (current_tenant_id);
```

---

## 2. DATA MODEL RELATIONSHIP DIAGRAM

```mermaid
erDiagram
    users ||--o{ qr_assignments : "assigns / deactivates"
    users ||--o{ audit_logs : "executes"
    users ||--o{ revoked_tokens : "owns"
    
    qr_codes ||--o{ qr_assignments : "has assignment history"
    qr_codes ||--o{ qr_scan_events : "logs public scans"

    qr_codes {
        int id PK
        string qr_id "e.g. QR-000001"
        string token "12-char secure random token"
        string status "UNASSIGNED, ACTIVE, DISABLED, RETIRED"
        string current_destination "Denormalized URL"
        string current_business_name "Denormalized name"
        string current_tenant_id "PHASE 1: Denormalized tenant_id"
        datetime created_at
        datetime updated_at
    }

    qr_assignments {
        int id PK
        int qr_code_id FK
        string business_name
        string destination_url
        string notes
        string tenant_id "PHASE 1: VRAJA AI business_id"
        string product_type "PHASE 1: review_manager | digital_card"
        string table_number "PHASE 1: Table identifier (optional)"
        boolean is_active "Partial unique index (at most 1 active per QR)"
        int assigned_by FK
        datetime assigned_at
        datetime deactivated_at
        int deactivated_by FK
        datetime expiry_date
    }

    qr_scan_events {
        int id PK
        int qr_code_id FK
        datetime scanned_at
        string result_type "redirect, unassigned, disabled, retired"
        string user_agent
        string ip_address
    }

    audit_logs {
        int id PK
        int user_id FK
        string action
        string entity_type
        int entity_id
        string details "JSON payload"
        string status "success | failed"
        string ip_address
        datetime created_at
    }

    users {
        int id PK
        string username
        string password_hash
        string display_name
        string role "ADMIN, OPERATOR"
        boolean is_active
        boolean must_change_password
        datetime created_at
        datetime updated_at
    }
```

---

## 3. MIGRATION AND ROLLBACK INSTRUCTIONS

### 3.1 Automatic Lightweight Migration (`init_db`)
The schema migration is fully integrated into `app.database.init_db()`. When the FastAPI application boots up or when `init_db()` is called:
1. SQLite PRAGMA table columns are inspected.
2. Missing columns (`tenant_id`, `product_type`, `table_number` on `qr_assignments`; `current_tenant_id` on `qr_codes`) are added via `ALTER TABLE ... ADD COLUMN ...`.
3. Indices `ix_qr_assignments_tenant_id`, `ix_qr_assignments_tenant_active`, and `ix_qr_codes_current_tenant_id` are created idempotently (`IF NOT EXISTS`).
4. Existing rows are preserved completely untouched. `tenant_id` evaluates to `NULL` on legacy rows without synthetic backfills.

### 3.2 CLI Migration & Rollback Tool (`app.migrations.phase1_migration_rollback`)
A dedicated Python migration module has been provided in `backend/app/migrations/phase1_migration_rollback.py`.

#### Running Forward Migration Manually:
```bash
cd backend
source venv/bin/activate
python -m app.migrations.phase1_migration_rollback --apply
```

#### Running Rollback:
```bash
cd backend
source venv/bin/activate
python -m app.migrations.phase1_migration_rollback --rollback
```
*Rollback Behavior:*
- Drops indices `ix_qr_assignments_tenant_id`, `ix_qr_assignments_tenant_active`, and `ix_qr_codes_current_tenant_id`.
- Drops columns `tenant_id`, `product_type`, `table_number` from `qr_assignments` and `current_tenant_id` from `qr_codes` using native SQLite `ALTER TABLE DROP COLUMN` (SQLite 3.35.0+) with an automated table-rebuild fallback for older SQLite installations.
- Pre-existing data in original columns is 100% preserved.

---

## 4. PHASE 1 TEST REPORT

All 35 automated tests in the QR System backend pass cleanly with zero failures and zero regressions:

```bash
cd backend
./venv/bin/pytest
```

### Test Suite Breakdown:
1. **`tests/test_phase1_schema_extension.py` (4 Tests — ALL PASSED):**
   - `test_phase1_schema_migration_clean_db`: Verifies table creation on a pristine database with all new columns and indices.
   - `test_phase1_migration_on_populated_legacy_db`: Verifies migration on a populated database with legacy records. Asserts that existing records remain intact and are **not** silently assigned synthetic tenants (`tenant_id IS NULL`).
   - `test_phase1_migration_rollback_and_reapply`: Verifies safe column drop during rollback and clean, idempotent reapplication.
   - `test_phase1_assignment_lifecycle_api`: Verifies full API lifecycle (`assign`, `reassign`, `deactivate`, `reactivate`, `retire`, `history`, and `GET /api/qr?tenant_id=...` filter).
2. **`tests/test_api.py` (14 Tests — ALL PASSED):**
   - Bulk QR generation, assignment, history, scanning, analytics, audit logging.
3. **`tests/test_phase3_1_hardening.py` (7 Tests — ALL PASSED):**
   - Security hardening, destination URL SSRF validation, operator permission boundaries.
4. **`tests/test_phase3_1_migration.py` (1 Test — PASSED):**
   - Baseline pre-Phase-3 migration verification.
5. **`tests/test_phase3_audit_trail.py` (1 Test — PASSED):**
   - Immutable audit trail recording for all assignment events.
6. **`tests/test_phase3_auth_security.py` (3 Tests — ALL PASSED):**
   - JWT authentication, mandatory password rotation, token blacklist revocation.
7. **`tests/test_phase3_backup_recovery.py` (3 Tests — ALL PASSED):**
   - SQLite WAL online hot backup and restore utilities.
8. **`tests/test_phase3_lifecycle_security.py` (2 Tests — ALL PASSED):**
   - Terminal QR retirement and temporary deactivation security invariants.

**Summary:** `35 passed, 0 failed, 0 skipped` in 9.62s.

---

## 5. PHASE 2 API INTEGRATION PREREQUISITES

With the database schema extended and tested, the system is primed for **Phase 2: Internal M2M Integration APIs**:

1. **Service Authentication Secret:**
   - Define `INTERNAL_SERVICE_SECRET` in `app/config.py` loaded from environment / `.env`.
   - Implement header validation for `X-Internal-Service-Key`.
2. **Target Endpoints for VRAJA AI Core:**
   - `GET /api/internal/tenants/{tenant_id}/qrs`: Query active and disabled QR codes allocated to a tenant.
   - `POST /api/internal/allocate-tenant-qr`: Programmatic allocation of an unassigned QR code to a tenant table/card destination.
   - `GET /api/internal/tenants/{tenant_id}/card-qr-image`: Direct high-resolution PNG generation of the dynamic redirect QR for Product B.
3. **Strict Boundary Adherence:**
   - These internal endpoints must be restricted to backend-to-backend traffic and never exposed to the public internet or the client Owner Portal.
