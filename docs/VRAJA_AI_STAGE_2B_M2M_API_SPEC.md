# VRAJA AI — STAGE 2B MACHINE-TO-MACHINE (M2M) API SPECIFICATION

> **Service:** Product C (Standalone QR Management System)  
> **Consumer:** VRAJA AI Main Platform (FastAPI Backend)  
> **Authentication:** Dedicated Header-Based Pre-Shared Secret (`X-Internal-Service-Key`)  
> **Status:** APPROVED & TESTED (62/62 Tests Passing)  
> **Protocol:** HTTP/1.1 REST + JSON / Image Streaming  
> **Base Path:** `/api/internal`

---

## 1. Overview & Architectural Principles

This document defines the authoritative contract for programmatic Machine-to-Machine (M2M) integration between the main VRAJA AI platform (`Customer_Churn_Predection_NLP`) and the standalone Product C QR Management System (`QR system`).

### Key Invariants
1. **Strict Service Separation:** Product C maintains its own database, lifecycle state machine, scan redirect engine (`/q/{token}`), and telemetry logging.
2. **Reuse Existing Inventory:** Programmatic allocation claims pre-generated `UNASSIGNED` physical/digital QR inventory. No parallel QR generation pipeline is introduced.
3. **No Human Auth Leakage:** Operator/admin JWT bearer tokens are strictly rejected on `/api/internal/*` routes. Internal calls authenticate via `X-Internal-Service-Key`.
4. **Tenant Subdomain & Path Binding:** Destination URLs are strictly validated against authorized platform domains, RFC 1123 tenant subdomains, and product-specific paths (`/review` or `/card`).
5. **Multi-Tenant Isolation:** All operations (`allocate`, `list`, `deactivate`, `reassign`, `asset`) enforce tenant boundaries. Tenant A cannot view or manipulate Tenant B's QR codes.

---

## 2. Authentication Contract

All internal endpoints require authentication via an HTTP request header:

| Header Name | Type | Description |
|:---|:---|:---|
| `X-Internal-Service-Key` | String | Pre-shared cryptographic secret shared between VRAJA AI backend and QR System. |

### Security Mechanisms:
- **Constant-Time Comparison:** Evaluated using `secrets.compare_digest` to prevent timing attacks.
- **Fail-Closed Configuration:** If `INTERNAL_SERVICE_ENABLED=False`, returns `403 Forbidden`. If `INTERNAL_SERVICE_KEY` is empty/unset, returns `503 Service Unavailable`.
- **Bearer Token Rejection:** Requests carrying only `Authorization: Bearer <jwt>` return `401 Unauthorized` (`Missing X-Internal-Service-Key header`).

---

## 3. Destination URL Validation Specification

Every destination URL submitted to `allocate` or `reassign` must pass validation implemented in `app.services.destination_validator.py`.

### Validation Rules Matrix:
1. **Scheme:**
   - Production domains: `https` is strictly required. `http` returns `422 Unprocessable Entity`.
   - Local dev domains (`lvh.me`, `localhost`): `http` is permitted.
2. **Domain Whitelist (`ALLOWED_DESTINATION_DOMAINS`):**
   - Must match configured platform domains (default: `vrajaai.com`, `lvh.me`, `localhost`).
   - Apex domain access (e.g. `https://vrajaai.com/review`) is prohibited. Subdomain is mandatory.
3. **Subdomain / Slug Syntax (RFC 1123):**
   - Regex: `^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$`
   - Max 63 characters, lowercase alphanumeric and hyphens. No leading/trailing hyphens.
4. **Reserved Subdomains (Blocked):**
   - `app`, `admin`, `api`, `auth`, `ops`, `ops-qr`, `qr`, `www`, `mail`, `status`, `cdn`, `static`, `staging`, `dev`, `test`, `localhost`, `internal`, `dashboard`, `portal`, `m2m`, `root`.
5. **Product-Path Binding:**
   - `review_manager` $\rightarrow$ Path MUST be `/review`.
   - `digital_card` $\rightarrow$ Path MUST be `/card`.
   - Any path mismatch returns `422 Unprocessable Entity`.
6. **SSRF & Network Boundary Protection:**
   - Direct IP addresses (IPv4 / IPv6 literals) are rejected.
   - Loopback (`127.0.0.0/8`), private networks (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`), and cloud link-local metadata (`169.254.169.254`) are strictly rejected.
   - Embedded credentials (`user:pass@host`) and path traversal segments (`..`) are rejected.

---

## 4. Endpoints Specification

### 4.1 Programmatic QR Allocation
**`POST /api/internal/tenants/{tenant_id}/allocate`**

Claims the next sequential `UNASSIGNED` QR code from Product C inventory, activates it, binds it to the tenant, and records an audit log.

- **URL Parameter:** `tenant_id` (string, required): VRAJA AI tenant slug.
- **Request Headers:** `X-Internal-Service-Key: <key>`, `Content-Type: application/json`
- **Request Body (`InternalAllocateRequest`):**
  ```json
  {
    "business_name": "Nasta Ghar Restaurant",
    "destination_url": "https://nastaghar.vrajaai.com/review?table=Table+4",
    "product_type": "review_manager",
    "table_number": "Table 4",
    "notes": "Table standee allocated via VRAJA AI backend",
    "idempotency_key": "m2m-alloc-nastaghar-review-Table 4"
  }
  ```
- **Response (`200 OK`, `InternalAllocateResponse`):**
  ```json
  {
    "qr_id": "QR-000101",
    "token": "tok101abc101",
    "redirect_url": "https://qr.vrajaai.com/q/tok101abc101",
    "destination_url": "https://nastaghar.vrajaai.com/review?table=Table+4",
    "business_name": "Nasta Ghar Restaurant",
    "tenant_id": "nastaghar",
    "product_type": "review_manager",
    "table_number": "Table 4",
    "status": "active",
    "assigned_at": "2026-11-29T22:30:00Z",
    "is_idempotent_replay": false
  }
  ```
- **Error Codes:**
  - `401 Unauthorized`: Missing or invalid M2M secret key.
  - `403 Forbidden`: M2M internal service is disabled.
  - `409 Conflict`: Inventory exhausted (`No unassigned QR codes available in inventory`) or active assignment collision.
  - `422 Unprocessable Entity`: Destination URL or product path validation failed.

---

### 4.2 Query Tenant QR Codes
**`GET /api/internal/tenants/{tenant_id}/qrs`**

Returns all QR codes allocated to the specified tenant, with optional product, status, and table filters.

- **URL Parameter:** `tenant_id` (string, required)
- **Query Parameters:**
  - `product_type` (string, optional): `review_manager` or `digital_card`.
  - `status` (string, optional): `active`, `disabled`, `unassigned`, `retired`.
  - `table_number` (string, optional): Filter by table number.
  - `limit` (int, default 100, max 500).
  - `offset` (int, default 0).
- **Request Headers:** `X-Internal-Service-Key: <key>`
- **Response (`200 OK`, `InternalTenantQRListResponse`):**
  ```json
  {
    "tenant_id": "nastaghar",
    "total_count": 1,
    "items": [
      {
        "qr_id": "QR-000101",
        "token": "tok101abc101",
        "redirect_url": "https://qr.vrajaai.com/q/tok101abc101",
        "destination_url": "https://nastaghar.vrajaai.com/review?table=Table+4",
        "business_name": "Nasta Ghar Restaurant",
        "tenant_id": "nastaghar",
        "product_type": "review_manager",
        "table_number": "Table 4",
        "status": "active",
        "assigned_at": "2026-11-29T22:30:00Z",
        "total_scans": 142
      }
    ]
  }
  ```

---

### 4.3 Tenant QR Deactivation
**`POST /api/internal/tenants/{tenant_id}/deactivate`**

Disables an individual QR code or all active QR codes for a tenant (e.g. during tenant suspension or table reconfiguration). Sets status to `DISABLED` while preserving destination configuration and scan history.

- **URL Parameter:** `tenant_id` (string, required)
- **Request Body (`InternalDeactivateRequest`):**
  ```json
  {
    "qr_id": "QR-000101",
    "product_type": null,
    "reason": "Table 4 relocated during dining room renovation"
  }
  ```
- **Response (`200 OK`, `InternalDeactivateResponse`):**
  ```json
  {
    "tenant_id": "nastaghar",
    "deactivated_count": 1,
    "deactivated_qr_ids": ["QR-000101"],
    "message": "QR code QR-000101 successfully disabled (destination preserved)."
  }
  ```
- **Error Codes:**
  - `400 Bad Request`: Cannot deactivate retired QR code.
  - `404 Not Found`: QR code is not assigned to this tenant.

---

### 4.4 Tenant QR Reassignment
**`POST /api/internal/tenants/{tenant_id}/reassign`**

Updates the destination URL or metadata for an active/disabled QR code belonging to the tenant. Archives the prior assignment record in `qr_assignments` and opens a new active record with full audit logging.

- **URL Parameter:** `tenant_id` (string, required)
- **Request Body (`InternalReassignRequest`):**
  ```json
  {
    "qr_id": "QR-000101",
    "new_destination_url": "https://nastaghar.vrajaai.com/review?table=Table+4+VIP",
    "business_name": "Nasta Ghar Restaurant",
    "table_number": "Table 4 VIP",
    "notes": "Upgraded table designation"
  }
  ```
- **Response (`200 OK`, `InternalAllocateResponse`):** Returns the updated allocation record.
- **Error Codes:**
  - `400 Bad Request`: Cannot reassign retired QR code.
  - `403 Forbidden` / `404 Not Found`: QR code does not belong to the tenant.
  - `422 Unprocessable Entity`: New destination URL validation failed.

---

### 4.5 Digital Card QR Image Asset Streaming
**`GET /api/internal/tenants/{tenant_id}/card-qr-asset`**

Directly renders and streams a high-resolution PNG image byte stream pointing to the tenant's Digital Card redirect gateway (`/q/{token}`).

- **URL Parameter:** `tenant_id` (string, required)
- **Request Headers:** `X-Internal-Service-Key: <key>`
- **Response (`200 OK`):**
  - `Content-Type: image/png`
  - `Content-Disposition: inline; filename="{tenant_id}_card_qr.png"`
  - Body: Binary PNG bytes (Magic bytes: `\x89PNG\r\n\x1a\n`).
- **Error Codes:**
  - `404 Not Found`: No active digital card QR exists for this tenant.

---

### 4.6 Specific QR Image Asset Streaming
**`GET /api/internal/tenants/{tenant_id}/qrs/{qr_id}/asset`**

Streams a high-resolution PNG image byte stream for any specific QR code owned by the tenant.

- **URL Parameters:** `tenant_id` (string), `qr_id` (string)
- **Request Headers:** `X-Internal-Service-Key: <key>`
- **Response (`200 OK`):**
  - `Content-Type: image/png`
  - Body: Binary PNG bytes.
- **Error Codes:**
  - `403 Forbidden`: QR code does not belong to this tenant.
  - `404 Not Found`: QR code not found.

---

## 5. Curl Usage Examples

### Allocate a Table QR for Review Manager
```bash
curl -X POST "http://localhost:8001/api/internal/tenants/nastaghar/allocate" \
  -H "X-Internal-Service-Key: test-internal-service-secret-key-32chars" \
  -H "Content-Type: application/json" \
  -d '{
    "business_name": "Nasta Ghar",
    "destination_url": "https://nastaghar.vrajaai.com/review?table=Table+4",
    "product_type": "review_manager",
    "table_number": "Table 4"
  }'
```

### Allocate a Digital Card QR
```bash
curl -X POST "http://localhost:8001/api/internal/tenants/stargym/allocate" \
  -H "X-Internal-Service-Key: test-internal-service-secret-key-32chars" \
  -H "Content-Type: application/json" \
  -d '{
    "business_name": "Star Gym",
    "destination_url": "https://stargym.vrajaai.com/card",
    "product_type": "digital_card"
  }'
```

### Stream Digital Card QR Image to File
```bash
curl -X GET "http://localhost:8001/api/internal/tenants/stargym/card-qr-asset" \
  -H "X-Internal-Service-Key: test-internal-service-secret-key-32chars" \
  --output stargym_card_qr.png
```

---

## 6. Stage 2C Handoff Notes

When Stage 2C begins:
1. **VRAJA AI Environment Configuration:**
   - Set `QR_SERVICE_INTERNAL_URL=http://localhost:8001` (or internal network service name).
   - Set `QR_SERVICE_INTERNAL_KEY=<shared-secret>`.
2. **Product B (Digital Card) Client Integration:**
   - In `backend/app/routers/business_cards.py`, replace dynamic client-side generation calls with a server-to-server proxy fetching `/api/internal/tenants/{tenant_id}/card-qr-asset`.
   - On tenant creation or digital card publication, invoke `POST /api/internal/tenants/{tenant_id}/allocate` with `product_type="digital_card"` and `destination_url="https://{slug}.vrajaai.com/card"`.
3. **Product A (Owner Portal) Invariant Check:**
   - Maintain the AGENTS.md invariant: `OwnerPortal.jsx` has NO client-facing QR generation or management controls. QR codes continue to be provisioned internally.
