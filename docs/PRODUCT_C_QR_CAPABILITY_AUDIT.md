# Product C (QR System) — Complete Capability Audit & Reuse Strategy

**Document Reference:** `QR-INT-STAGE2B-CAPABILITY-AUDIT`  
**Target Repository:** `/Volumes/D-Drive/Developer/QR system`  
**Commit Baseline:** `ff34816` (Phase 1 Schema Extension Verified)  
**Objective:** Audit all existing Product C capabilities, models, services, routers, and lifecycle mechanisms to guarantee maximum reuse and prevent duplicate architectures.

---

## 1. Capability Audit Matrix

| Capability | Existing Implementation | Existing API / Service | Classification | Reuse Strategy | Missing Integration Requirement |
| :--- | :--- | :--- | :---: | :--- | :--- |
| **QR Inventory** | `QRCode` model with sequential IDs (`QR-000001`), secure random tokens, and status (`unassigned`, `active`, `disabled`, `retired`). | `POST /api/qr/bulk-generate`<br/>`GET /api/qr`<br/>`GET /api/qr/stats` | `EXISTING — REUSE` | Reuse pre-generated `UNASSIGNED` codes from inventory. Do not generate ad-hoc codes when inventory exists. | Auto-select first available `UNASSIGNED` inventory item for tenant allocation. |
| **QR Allocation** | `QRAssignment` model with partial unique index `ix_qr_assignments_active`. `assign_qr()` in `routers/assignment.py`. | `POST /api/qr/{id}/assign` | `EXISTING — EXTEND` | Reuse existing `QRAssignment` schema, active status flags, and `qr_codes` denormalized fields. | Provide programmatic M2M allocation (`POST /api/internal/tenants/{tenant_id}/allocate`) without requiring UI manual QR ID selection. |
| **QR Activation** | `reactivate_qr()` in `routers/assignment.py`. Transitions `DISABLED` -> `ACTIVE` while preserving destination. | `POST /api/qr/{id}/reactivate` | `EXISTING — REUSE` | Reuse lifecycle transition logic and status checks. | Support programmatic reactivation within tenant scope. |
| **QR Deactivation** | `deactivate_qr()` in `routers/assignment.py`. Sets `status = DISABLED` while preserving destination. | `POST /api/qr/{id}/deactivate` | `EXISTING — EXTEND` | Reuse `DISABLED` state behavior and gateway response handling. | Provide tenant-scoped deactivation (`POST /api/internal/tenants/{tenant_id}/deactivate` or per-QR) with tenant ownership verification. |
| **QR Reassignment** | `reassign_qr()` in `routers/assignment.py`. Deactivates prior assignment, inserts new record, updates `QRCode`. | `POST /api/qr/{id}/reassign` | `EXISTING — EXTEND` | Reuse historical assignment logging, deactivation timestamping, and denormalized cache updates. | Add M2M endpoint with tenant ownership verification, VRAJA AI destination validation, and idempotency. |
| **Token Generation** | `generate_token()` in `services/qr_generator.py`. 12-char cryptographic token (`secrets.choice`). | Internal service function | `EXISTING — REUSE` | 100% reuse existing generator. Never create a secondary token generator. | None. Existing generator is robust and collision-protected. |
| **Redirect Gateway** | `public_redirect()` in `routers/scanning.py`. Routes `/q/{token}` and `/qr/{token}`. 302 to destination. | `GET /q/{token}`<br/>`GET /qr/{token}` | `EXISTING — REUSE` | 100% reuse without modification. Printed standees scan through `/q/{token}`. | None. Gateway is already fully operational. |
| **Scan Telemetry** | `QRScanEvent` table logging `scanned_at`, `result_type`, `user_agent`, `ip_address`. | `GET /api/analytics/overview`<br/>`GET /api/analytics/scans/realtime` | `EXISTING — REUSE` | 100% reuse. Every scan through `/q/{token}` automatically logs telemetry. | None. Telemetry pipeline is active. |
| **QR Asset Generation** | `generate_qr_png_bytes()` in `services/qr_printer.py` using `qrcode` with `ERROR_CORRECT_H` and `Pillow`. | Internal service function | `EXISTING — REUSE` | 100% reuse `generate_qr_png_bytes` pointing to `{BASE_URL}/q/{token}`. | None. Existing image generator produces high-resolution PNGs. |
| **Asset Retrieval** | `export_png()` and `export_pdf()` in `routers/printing.py`. | `GET /api/qr/export/png/{id}`<br/>`POST /api/qr/export/pdf` | `EXISTING — EXTEND` | Reuse image generator and streaming response architecture. | Provide tenant-isolated M2M asset streaming (`GET /api/internal/tenants/{tenant_id}/qrs/{qr_id}/asset`). |
| **Assignment History** | `QRAssignment` records linked to `QRCode.assignments`. Tracks `assigned_at`, `deactivated_at`, `notes`. | `GET /api/qr/{id}/history` | `EXISTING — REUSE` | 100% reuse existing relationship and schema. | Query historical assignments filtered by `tenant_id`. |
| **Audit Logging** | `AuditLog` table tracking `action`, `entity_type`, `entity_id`, `details` (JSON), `status`. | `routers/admin.py` audit log endpoints | `EXISTING — REUSE` | Write integration mutation events to `AuditLog` with `action="internal_*"`, capturing idempotency key and actor. | Ensure no credentials or raw token secrets are leaked into `details`. |
| **Authentication** | JWT Bearer authentication (`get_current_user`, `get_admin_user`) for interactive users. | `POST /api/auth/login` | `MISSING — IMPLEMENT` | Existing auth is for human operators; do not reuse human sessions for M2M. | Implement `X-Internal-Service-Key` dependency with constant-time secret comparison. |
| **Tenant Isolation** | Multi-tenant fields exist (`tenant_id`, `current_tenant_id`) from Phase 1. | `GET /api/qr?tenant_id=...` | `EXISTING — EXTEND` | Reuse indexed `tenant_id` columns and partial unique indexes. | Enforce strict tenant ownership validation on every internal mutation and retrieval endpoint. |
| **Product-Type Handling** | `QRAssignment.product_type` column (default `'review_manager'`). | `routers/assignment.py` | `EXISTING — REUSE` | Support `'review_manager'` and `'digital_card'` product categories. | Validate matching product type during allocation and asset retrieval. |

---

## 2. Identified Existing Services & Modules to Reuse Directly

1. **`app.services.qr_generator`:**
   - `generate_token(length=12)`: Generates cryptographic random tokens.
   - `get_qr_redirect_url(token)`: Constructs canonical redirect URL `{BASE_URL}/q/{token}`.
   - `bulk_generate_qr_codes(db, quantity)`: Pre-populates unassigned inventory.
2. **`app.services.qr_printer`:**
   - `generate_qr_png_bytes(data, size, border, label)`: Renders high-resolution QR matrix image bytes.
3. **`app.models`:**
   - `QRCode`, `QRAssignment`, `QRScanEvent`, `AuditLog`, `QRStatus`.
   - All columns (`tenant_id`, `product_type`, `table_number`, `current_tenant_id`) and indexes from Phase 1.
4. **`app.database`:**
   - `get_db()`: Database session dependency.
   - Transactional commit and rollback semantics.
5. **`app.routers.scanning`:**
   - `/q/{token}`: Permanent 302 redirect gateway with real-time scan logging.

---

## 3. Missing Integration Functionality to Implement

1. **Internal M2M Service Authentication (`app/auth_m2m.py`):**
   - Header: `X-Internal-Service-Key`.
   - Settings: `INTERNAL_SERVICE_ENABLED` (bool), `INTERNAL_SERVICE_KEY` (string).
   - Validation: Constant-time comparison (`secrets.compare_digest`).
   - Fail-closed: 401 if key missing/invalid, 403 if internal service is disabled or unconfigured.
2. **VRAJA AI Destination Validator (`app/services/destination_validator.py`):**
   - Whitelist validation for `{tenant_slug}.{platform_domain}/review` and `{tenant_slug}.{platform_domain}/card`.
   - Support for local testing with `lvh.me` and approved dev ports.
   - Strict rejection of loopback, private IP, metadata, credentials, unsafe schemes, and foreign domains.
3. **Internal M2M Router (`app/routers/internal_m2m.py`):**
   - Prefix: `/api/internal`
   - Operations:
     1. `POST /api/internal/tenants/{tenant_id}/allocate`: Allocates next unassigned inventory QR to tenant/product with idempotency.
     2. `GET /api/internal/tenants/{tenant_id}/qrs`: Queries tenant QR assignments with filters.
     3. `POST /api/internal/tenants/{tenant_id}/deactivate`: Deactivates all or specific tenant QRs.
     4. `POST /api/internal/tenants/{tenant_id}/reassign`: Reassigns a tenant QR code to a new destination.
     5. `GET /api/internal/tenants/{tenant_id}/card-qr-asset`: Streams high-res PNG for Product B Digital Card.
4. **Idempotency Store / Handler:**
   - Prevents double-allocation or race conditions on repeated network requests.
