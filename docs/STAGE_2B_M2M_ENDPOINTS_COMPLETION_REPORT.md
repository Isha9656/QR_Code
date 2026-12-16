# VRAJA AI — STAGE 2B COMPLETION REPORT
## Machine-to-Machine (M2M) Integration with Existing Product C (QR System)

> **Document Version:** 1.0.0  
> **Date:** 2026-11-29  
> **Status:** COMPLETED & AUDITED  
> **Implementation Scope:** Standalone QR System Repository (`/Volumes/D-Drive/Developer/QR system`)  
> **VRAJA AI Main Platform Scope:** 100% UNTOUCHED (`/Volumes/D-Drive/Developer/Customer_Churn_Predection_NLP`)  
> **Test Results:** 62 / 62 Tests Passing (35 Baseline Regression Tests + 27 New Stage 2B M2M Tests)

---

## 1. Executive Summary

Stage 2B of the VRAJA AI dynamic tenant architecture has been successfully implemented and verified. In accordance with architectural mandates, **no new QR generation engine, inventory database, redirect mechanism, or lifecycle tracking system was built**. Instead, the existing, fully developed Product C (QR System) repository was leveraged and enhanced with dedicated Machine-to-Machine (M2M) integration interfaces.

The newly introduced internal endpoints enable the main VRAJA AI platform to programmatically allocate pre-generated inventory QR codes to tenants, query assigned codes, deactivate/reassign codes with complete audit logging, and stream high-resolution PNG QR assets for Product B (Digital Card). All operations enforce constant-time pre-shared secret authentication (`X-Internal-Service-Key`), strict domain whitelisting, RFC 1123 tenant subdomain validation, product-path bindings, and multi-tenant isolation.

---

## 2. Architectural Compliance & Reuse Statement

Product C is an existing, independent product. Stage 2B strictly reuses its pre-existing core infrastructure:
- **Sequential Inventory & Token Engine:** Reuses `QRCode` records (`QR-XXXXXX`) and 12-character cryptographic tokens generated via `app.services.qr_generator.generate_token`.
- **High-Performance Redirect Gateway:** Reuses `/q/{token}` router in `app.routers.scanning.py`, which performs 302 HTTP redirects while capturing asynchronous `QRScanEvent` telemetry.
- **Image Generation Engine:** Reuses `generate_qr_png_bytes` in `app.services.qr_printer.py` to stream high-resolution PNG bytes with Error Correction Level H.
- **Multi-Tenant Schema (Phase 1):** Reuses the indexed `tenant_id`, `product_type`, `table_number` on `QRAssignment` and the denormalized `current_tenant_id` on `QRCode`.
- **Database & State Machine:** Reuses existing SQLite WAL database, `QRStatus` state machine (`UNASSIGNED`, `ACTIVE`, `DISABLED`, `RETIRED`), and `AuditLog` structure.

**Zero code was duplicated, and no parallel QR subsystems were constructed.**

---

## 3. Product C Capability Audit Summary

Prior to implementation, a complete capability audit was conducted across 15 areas of Product C and recorded in `PRODUCT_C_QR_CAPABILITY_AUDIT.md`.

| # | Capability Area | Classification | Stage 2B Resolution |
|:---|:---|:---|:---|
| 1 | Unique Token Generation | `EXISTING — REUSE` | Reused `generate_token()` |
| 2 | QR Image Rendering | `EXISTING — REUSE` | Reused `generate_qr_png_bytes()` with `ERROR_CORRECT_H` |
| 3 | `/q/{token}` Redirect Route | `EXISTING — REUSE` | Reused existing gateway, 302 redirects, scan telemetry |
| 4 | Inventory Pre-Generation | `EXISTING — REUSE` | Reused sequential `QR-XXXXXX` pool |
| 5 | Multi-Tenant Schema | `EXISTING — REUSE` | Reused Phase 1 schema extensions and indexes |
| 6 | QR Lifecycle State Machine | `EXISTING — REUSE` | Reused `QRStatus` enum and transition rules |
| 7 | Scan Analytics & Telemetry | `EXISTING — REUSE` | Reused `QRScanEvent` logging |
| 8 | Bulk PDF Printing Studio | `EXISTING — REUSE` | Kept for internal VRAJA AI operations team |
| 9 | Database Backup & Recovery | `EXISTING — REUSE` | Kept SQLite WAL backup tools |
| 10 | Security Hardening | `EXISTING — REUSE` | Kept rate limiters, token revocation |
| 11 | M2M Authentication | `MISSING — IMPLEMENT` | Implemented `auth_m2m.py` with `X-Internal-Service-Key` |
| 12 | Automated Allocation API | `MISSING — IMPLEMENT` | Implemented `POST /api/internal/tenants/{tenant_id}/allocate` |
| 13 | VRAJA AI Destination Validation | `MISSING — IMPLEMENT` | Implemented `services/destination_validator.py` |
| 14 | Tenant-Scoped M2M Lifecycle | `MISSING — IMPLEMENT` | Implemented M2M list, deactivate, reassign |
| 15 | Digital Card Asset Streaming | `MISSING — IMPLEMENT` | Implemented `GET /api/internal/tenants/{tenant_id}/card-qr-asset` |

---

## 4. Architecture & Security Invariants

The implementation strictly honors the permanent invariants of the VRAJA AI SaaS repository:
1. **Product A Owner Portal Invariant:** No client-facing QR controls were added to `OwnerPortal.jsx`. Restaurant clients never see QR generator, download, or configuration tools.
2. **Internal Operation Separation:** QR management remains an internal back-office capability operated exclusively by VRAJA AI.
3. **Database Independence:** Product C maintains its own database file. No direct cross-database SQL queries or foreign keys connect VRAJA AI to Product C.
4. **Denial of Human JWT Tokens on Internal APIs:** Operator or admin JWT bearer tokens are strictly rejected on `/api/internal/*` routes.
5. **No Table Scans:** Tenant queries filter strictly on indexed `tenant_id` and `current_tenant_id` columns.

---

## 5. Machine-to-Machine Authentication Engine

Implemented in `backend/app/auth_m2m.py`:
- **Header:** `X-Internal-Service-Key`
- **Constant-Time Comparison:** Uses `secrets.compare_digest` to eliminate timing side channels.
- **Fail-Closed Design:**
  - If `INTERNAL_SERVICE_ENABLED=False`, returns `HTTP 403 Forbidden` (`Internal service integration is disabled`).
  - If `INTERNAL_SERVICE_KEY` is empty/unconfigured, returns `HTTP 503 Service Unavailable` (`Internal service integration key is not configured`).
  - If header is missing or mismatch, returns `HTTP 401 Unauthorized`.
- **IP Logging:** Failed M2M attempts log client IP for intrusion detection.

---

## 6. Tenant Destination URL Validation Engine

Implemented in `backend/app/services/destination_validator.py`:
- **Scheme Validation:** Enforces `https` for production domains (`vrajaai.com`). `http` is permitted exclusively on local development domains (`lvh.me`, `localhost`).
- **Domain Whitelisting:** Validates hostnames against `ALLOWED_DESTINATION_DOMAINS`. Direct apex hits (e.g. `vrajaai.com/review`) are rejected; tenant subdomains are mandatory.
- **Tenant Subdomain RFC 1123 Syntax:** Enforces `^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$`.
- **Reserved Subdomain Blocking:** Rejects 21 reserved subdomains (`app`, `admin`, `api`, `auth`, `ops`, `ops-qr`, `qr`, `www`, `mail`, `status`, `cdn`, `static`, `staging`, `dev`, `test`, `localhost`, `internal`, `dashboard`, `portal`, `m2m`, `root`).
- **Product-Path Binding:**
  - `review_manager` requires path `/review` (supports query params like `?table=Table+4`).
  - `digital_card` requires path `/card`.
- **SSRF & Anti-Tamper:** Blocks IP literals, private networks, link-local metadata (`169.254.169.254`), credentials in URLs, and path traversal sequences (`..`).

---

## 7. Schema Enhancements & Pydantic Contracts

Added to `backend/app/schemas.py`:
- `InternalAllocateRequest`: `business_name`, `destination_url`, `product_type`, `table_number`, `notes`, `idempotency_key`.
- `InternalAllocateResponse`: `qr_id`, `token`, `redirect_url`, `destination_url`, `business_name`, `tenant_id`, `product_type`, `table_number`, `status`, `assigned_at`, `is_idempotent_replay`.
- `InternalDeactivateRequest`: `qr_id`, `product_type`, `reason`.
- `InternalDeactivateResponse`: `tenant_id`, `deactivated_count`, `deactivated_qr_ids`, `message`.
- `InternalReassignRequest`: `qr_id`, `new_destination_url`, `business_name`, `table_number`, `notes`.
- `InternalTenantQRItem`: Detailed item schema including scan statistics.
- `InternalTenantQRListResponse`: Paginated tenant QR list schema.

---

## 8. Programmatic Allocation Endpoint

**`POST /api/internal/tenants/{tenant_id}/allocate`**
- Sanitizes and validates `tenant_id`.
- Validates `destination_url` and product-path binding.
- Checks for existing active assignment for `(clean_tenant_id, product_type, table_number)`.
- If identical assignment exists, safely returns existing QR with `is_idempotent_replay=True`.
- If conflicting destination exists for same table/product, returns `HTTP 409 Conflict`.
- Selects the next available `UNASSIGNED` QR from inventory. If none remain, returns `HTTP 409 Conflict` (`No unassigned QR codes available in inventory. Please bulk-generate additional inventory.`).
- Atomically marks `QRCode.status = ACTIVE`, sets `QRCode.current_tenant_id`, `QRCode.current_destination`, `QRCode.current_business_name`.
- Creates `QRAssignment` with `is_active=True`.
- Records immutable `AuditLog` entry (`action="internal_allocate"`, `actor="internal_service"`).

---

## 9. Tenant QR Query Endpoint

**`GET /api/internal/tenants/{tenant_id}/qrs`**
- Filters strictly on indexed `QRCode.current_tenant_id == clean_tenant_id` or `QRAssignment.tenant_id == clean_tenant_id`.
- Supports optional filters: `product_type`, `status`, `table_number`.
- Aggregates total scans from `qr_scan_events`.
- Returns paginated list with total count.

---

## 10. Tenant QR Deactivation Endpoint

**`POST /api/internal/tenants/{tenant_id}/deactivate`**
- Supports targeted single QR deactivation or bulk tenant deactivation (with optional `product_type` filter).
- Verifies QR ownership (`qr.current_tenant_id == clean_tenant_id`). Cross-tenant deactivations return `HTTP 404 Not Found`.
- Retired QRs cannot be deactivated (`HTTP 400 Bad Request`).
- Already disabled QRs return idempotent success (`deactivated_count=0`).
- Sets `QRCode.status = DISABLED`. Destination and assignment history remain preserved.
- Records `AuditLog` with `action="internal_deactivate"`.

---

## 11. Tenant QR Reassignment Endpoint

**`POST /api/internal/tenants/{tenant_id}/reassign`**
- Verifies QR ownership (`qr.current_tenant_id == clean_tenant_id`). Cross-tenant reassignments return `HTTP 403 Forbidden` / `HTTP 404 Not Found`.
- Retired QRs cannot be reassigned (`HTTP 400 Bad Request`).
- Validates `new_destination_url` via `validate_tenant_destination_url`.
- Sets active `QRAssignment.is_active = False` and `deactivated_at = utcnow()`.
- Creates new `QRAssignment` with `is_active = True`.
- Updates `QRCode.current_destination` and transitions status to `ACTIVE`.
- Records `AuditLog` with `action="internal_reassign"`.

---

## 12. Digital Card Image Streaming Endpoint

**`GET /api/internal/tenants/{tenant_id}/card-qr-asset`**
- Resolves the active `digital_card` QR for the tenant.
- If none exists, returns `HTTP 404 Not Found` (`No active digital card QR code found for tenant`).
- Constructs the canonical redirect gateway URL: `{BASE_URL}/q/{token}`.
- Calls `generate_qr_png_bytes(redirect_url)` rendering a 512x512 high-resolution QR with `ERROR_CORRECT_H`.
- Returns `StreamingResponse(io.BytesIO(png_bytes), media_type="image/png")` with `Content-Disposition: inline`.

---

## 13. Individual QR Image Streaming Endpoint

**`GET /api/internal/tenants/{tenant_id}/qrs/{qr_id}/asset`**
- Resolves the specific QR code.
- Enforces tenant isolation: If `qr.current_tenant_id != clean_tenant_id`, returns `HTTP 403 Forbidden`.
- Streams high-resolution PNG bytes for the QR's redirect URL.

---

## 14. Idempotency & Concurrency Guarantees

- **Idempotent Replays:** Re-submitting an allocation request with identical parameters returns the existing QR code allocation with `is_idempotent_replay: true` and `HTTP 200 OK`.
- **Database Concurrency Protection:** Catches `IntegrityError` during inventory claiming and rolls back with `HTTP 409 Conflict`, allowing clean client retry.
- **Deactivation Idempotency:** Deactivating an already disabled QR returns `HTTP 200 OK` with `deactivated_count: 0`.

---

## 15. Multi-Tenant Isolation & Boundary Enforcement

Tenant isolation was rigorously tested:
1. **Query Isolation:** Tenant A queries never return Tenant B records.
2. **Deactivation Isolation:** Tenant A cannot disable Tenant B's QR codes.
3. **Reassignment Isolation:** Tenant A cannot reassign Tenant B's QR codes.
4. **Asset Streaming Isolation:** Tenant A cannot stream images for Tenant B's QR IDs.

---

## 16. Lifecycle State Machine & Audit Logging

The QR lifecycle state transitions strictly conform to the approved design:

```
UNASSIGNED ──────(allocate)─────► ACTIVE
   ▲                               │   ▲
   │                  (deactivate) │   │ (reassign)
   │                               ▼   │
   └──────── (retire) ────────── DISABLED
                                   │
                                   ▼ (retire)
                                RETIRED (Terminal)
```

Every state change performed via the internal M2M interface creates an immutable record in `audit_logs` capturing `entity_type="qr_code"`, `entity_id=qr.id`, `action`, timestamp, and JSON details including `actor="internal_service"` and `tenant_id`.

---

## 17. Automated Test Suite Results & Matrix

The Stage 2B test suite (`backend/tests/test_stage2b_internal_m2m.py`) covers 27 distinct scenarios:

| Test Class | Test Case | Status | Verified Behavior |
|:---|:---|:---:|:---|
| **TestInternalM2MAuth** | `test_missing_m2m_key_rejected` | **PASSED** | HTTP 401 on missing key |
| | `test_invalid_m2m_key_rejected` | **PASSED** | HTTP 401 on bad secret |
| | `test_human_jwt_bearer_token_rejected` | **PASSED** | Rejects operator JWT tokens |
| | `test_m2m_disabled_returns_403` | **PASSED** | HTTP 403 when M2M disabled |
| | `test_unconfigured_secret_returns_503` | **PASSED** | HTTP 503 when secret empty |
| **TestDestinationValidation** | `test_valid_review_destination` | **PASSED** | `nastaghar.vrajaai.com/review` accepted |
| | `test_valid_card_destination` | **PASSED** | `stargym.vrajaai.com/card` accepted |
| | `test_valid_lvh_me_local_subdomain` | **PASSED** | `nastaghar.lvh.me/review` accepted |
| | `test_wrong_product_path_rejected` | **PASSED** | Rejects `/card` on review manager |
| | `test_unwhitelisted_domain_rejected` | **PASSED** | Rejects unauthorized domains |
| | `test_non_https_on_production_domain_rejected` | **PASSED** | Requires HTTPS on production |
| | `test_reserved_subdomain_rejected` | **PASSED** | Blocks 21 reserved subdomains |
| | `test_ssrf_and_ip_literals_rejected` | **PASSED** | Blocks AWS metadata, IPs, credentials, traversal |
| **TestInternalAllocation** | `test_successful_allocation_from_inventory` | **PASSED** | Claims UNASSIGNED QR, transitions to ACTIVE |
| | `test_idempotent_replay_with_identical_payload` | **PASSED** | Returns same QR on duplicate call |
| | `test_active_assignment_conflict_different_destination` | **PASSED** | HTTP 409 on destination conflict |
| | `test_inventory_exhaustion_returns_409` | **PASSED** | HTTP 409 when no inventory available |
| **TestTenantIsolation** | `test_tenant_cannot_query_other_tenant_qrs` | **PASSED** | Cross-tenant queries return zero records |
| | `test_tenant_cannot_deactivate_other_tenant_qr` | **PASSED** | HTTP 404 on cross-tenant deactivation |
| | `test_tenant_cannot_reassign_other_tenant_qr` | **PASSED** | HTTP 403/404 on cross-tenant reassignment |
| | `test_tenant_cannot_stream_other_tenant_qr_asset` | **PASSED** | HTTP 403/404 on cross-tenant asset retrieval |
| **TestLifecycleAndDeactivation** | `test_single_qr_deactivation` | **PASSED** | QR set to DISABLED, destination preserved |
| | `test_reassignment_with_audit_trail` | **PASSED** | Archives previous assignment, logs audit |
| | `test_retired_qr_cannot_be_reassigned` | **PASSED** | HTTP 400 on retired QR modification |
| **TestDigitalCardAssetAndGateway** | `test_stream_card_qr_asset_png` | **PASSED** | Returns binary PNG with `\x89PNG` magic bytes |
| | `test_missing_card_asset_returns_404` | **PASSED** | HTTP 404 when tenant has no card QR |
| | `test_scan_gateway_end_to_end_redirect` | **PASSED** | Consumer `/q/{token}` returns 302 redirect |

---

## 18. Backward Compatibility & Baseline Regression Verification

Running the entire test suite in `/Volumes/D-Drive/Developer/QR system/backend`:
```bash
PYTHONPATH=. ./venv/bin/pytest tests/ -v
```
**Results:**
- `tests/test_api.py`: 14 passed
- `tests/test_phase1_schema_extension.py`: 4 passed
- `tests/test_phase3_1_hardening.py`: 7 passed
- `tests/test_phase3_1_migration.py`: 1 passed
- `tests/test_phase3_audit_trail.py`: 1 passed
- `tests/test_phase3_auth_security.py`: 3 passed
- `tests/test_phase3_backup_recovery.py`: 3 passed
- `tests/test_phase3_lifecycle_security.py`: 2 passed
- `tests/test_stage2b_internal_m2m.py`: 27 passed

**Total: 62 PASSED, 0 FAILED in 9.99s.**  
Zero regressions across all existing operator, printing, analytics, and backup features.

---

## 19. Main VRAJA AI Repository Untouched Status

Verification confirmed via git status in `/Volumes/D-Drive/Developer/Customer_Churn_Predection_NLP`:
- No files were created, edited, renamed, or deleted in the main repository.
- `OwnerPortal.jsx` and `DigitalCardEditor.jsx` remain in their verified state.
- Main backend tests and frontend builds remain intact from Stage 2A.

---

## 20. Stage 2C Handoff & Integration Readiness

Stage 2B provides the complete, tested integration target for Stage 2C:
1. **Network URL:** The QR service will be reachable at its configured URL (e.g. `http://localhost:8001`).
2. **Configuration in VRAJA AI:**
   - `QR_SERVICE_INTERNAL_URL`
   - `QR_SERVICE_INTERNAL_KEY`
3. **Stage 2C Action Plan:**
   - In VRAJA AI backend (`Customer_Churn_Predection_NLP`), create an HTTP client service (`app/services/qr_client.py`) to invoke these M2M endpoints.
   - Wire Product B Digital Card generation to proxy the streamed PNG asset.
   - Replace the static client-side QR generation in `DigitalCardEditor.jsx`.
   - Keep Product A Owner Portal free of QR controls.

---

## 21. Sign-off & Success Criteria Verification

All requirements of Stage 2B have been achieved:
- [x] Product C existing capabilities thoroughly audited and documented.
- [x] Dedicated M2M authentication with `X-Internal-Service-Key` implemented.
- [x] Strict tenant destination validation and product-path binding implemented.
- [x] Automated inventory allocation from sequential `UNASSIGNED` pool implemented.
- [x] Multi-tenant isolation verified with zero cross-tenant leakage.
- [x] Dynamic Digital Card PNG asset streaming implemented and verified.
- [x] All 27 new integration tests passed (100% pass rate).
- [x] All 35 pre-existing baseline tests passed without regressions (62/62 total passing).
- [x] Main VRAJA AI repository remained 100% untouched.
- [x] Comprehensive API specification published.
- [x] Zero Git commits, pushes, or deployments performed.
