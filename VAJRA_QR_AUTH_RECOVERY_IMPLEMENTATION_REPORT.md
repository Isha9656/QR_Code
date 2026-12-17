# VAJRA QR Management System — Secure Administrator Authentication & Email OTP Recovery Implementation Report

**Repository:** `https://github.com/Isha9656/QR_Code.git`  
**Feature Branch:** `feature/qr-secure-admin-recovery` (Draft PR #2: `https://github.com/Isha9656/QR_Code/pull/2`)  
**Approved QR Owner Identity:** `vajra.techworks@gmail.com`  

---

## 1. Existing QR Authentication Architecture & Security Review Findings
Prior to this change, the QR Management System (`backend/app/auth.py`, `backend/app/routers/auth.py`, `backend/app/models.py`) used username-only authentication (`User.username`), HS256 JWTs without `token_version`, `RevokedToken` on logout, and `password_changed_at` (with a 2s grace window).

### Final Security Review Verification
- **Exclusive Owner Identity:** `is_approved_qr_admin()` enforces `is_active == True`, `role in (SUPER_ADMIN, ADMIN)`, and `email == "vajra.techworks@gmail.com"` at login, `get_admin_user`, `get_super_admin_user`, user creation, and role updates. Username compatibility (`"admin"`) cannot bypass the email check.
- **Operator Isolation:** Restricted operator accounts retain existing operational permissions; operator-to-admin escalation returns `403 Forbidden`.
- **Token Version & Concurrent Login Protection:** JWTs include `"tv"` (`user.token_version`). OTP resets and admin resets increment `token_version`, immediately invalidating all prior JWTs (and rejecting legacy JWTs without `"tv"` once `token_version > 1`). `POST /api/auth/login` refreshes the user record and verifies `password_hash` did not change during login before issuing a JWT.
- **HTTPS & Proxy Spoofing Protection:** `require_https()` accepts only `request.scope["scheme"] == "https"` (set by Uvicorn `--proxy-headers` from `TRUSTED_PROXIES`), rejecting spoofed `X-Forwarded-Proto: https` headers with `403 HTTPS required`.
- **Fail-Closed Recovery & Namespace Isolation:** `qr:auth:v1:login:*` and `qr:auth:v1:password-reset:*` with independent `QR_OTP_HMAC_SECRET` ensure complete isolation from main VAJRA (`vajra:auth:v1:*`). Valkey or SMTP unavailability returns `503 Recovery unavailable.`.
- **Dependency Audits:**
  - `npm audit` (including `devDependencies`): Fixed `vite` critical advisory (`GHSA-p4f5-76q4-ffq7`) via `npm audit fix` → **0 vulnerabilities**.
  - `pip-audit`: Upgraded `python-jose[cryptography]` to `3.4.0` and `python-multipart` to `0.0.9`. Remaining advisories in `fastapi==0.104.1`/`starlette==0.27.0` and `pillow==10.1.0` are noted as follow-up maintenance upgrades (upgrading `starlette` to `0.35+` requires updating `TestClient` redirect/test expectations).

---

## 2. Actual AWS Infrastructure Inspection Evidence (`vajra-aws` / `3.111.113.29`)
Read-only inspection confirmed:
- **OS & Resources:** Ubuntu 24.04, 1.9 GiB RAM (1.1 GiB available + 2.0 GiB swap), 19 GiB disk (13 GiB / 65% free).
- **Repository & Virtualenv:** `/home/ubuntu/apps/vajra-qr` with virtualenv at `/home/ubuntu/apps/vajra-qr/backend/.venv` (note: `.venv`, not `venv`).
- **Production Database:** `/home/ubuntu/apps/vajra-qr/backend/qr_system.db` (156 KB).
- **Existing Admin Record:** `id=1, username='admin', role='ADMIN', is_active=1, must_change_password=1` (no `email` column yet).
- **Systemd Service (`qr-backend.service`):** Runs as `ubuntu:ubuntu`, `WorkingDirectory=/home/ubuntu/apps/vajra-qr/backend`, `EnvironmentFile=/home/ubuntu/apps/vajra-qr/backend/.env`, `ExecStart=/home/ubuntu/apps/vajra-qr/backend/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8001 --workers 1`, `UMask=0077`, `NoNewPrivileges=true`, `PrivateTmp=true`.
- **Nginx & Frontend:** Frontend served from `/var/www/vajra/qr` (`root /var/www/vajra`). Routes `/qr`, `/qr/assets/`, `/qr/`, `/qr-api/` (`127.0.0.1:8001/`), and `/q/` (`127.0.0.1:8001/q/`). Note: `/qr-api/` and `/q/` currently restrict access to `127.0.0.1`/`::1` pending HTTPS release.
- **Occupied Ports:** `80` (nginx), `8000` (vajra-api), `8001` (qr-backend), `8100` (vajra staging), `8443` (vajra staging nginx), `6379` (valkey), `6380` (vajra staging valkey), `3001` (vajra-contact).

---

## 3. Isolated QR Staging Environment & Regression Results
An isolated QR staging stack is running on `vajra-aws` under `/home/ubuntu/apps/vajra-qr-staging`:
- **Staging Valkey:** `127.0.0.1:6381` (password in `valkey-staging.conf`, never on CLI).
- **Staging Backend:** `127.0.0.1:8002` with synthetic `qr_staging.db`, independent `SECRET_KEY`, and independent `QR_OTP_HMAC_SECRET`.
- **Staging HTTPS Proxy:** `127.0.0.1:8444` (self-signed TLS cert; no new public ports).
- **Real Valkey Integration Test on Staging (`127.0.0.1:6381`):** `test_real_valkey_otp_recovery_integration` **PASSED**.
- **Staging Endpoint & Phase 6 QR Lifecycle Regression Verification (`https://127.0.0.1:8444`):**
  - `GET /qr-api/api/health` → `200 OK` (`healthy`)
  - `GET /qr/` → `200 OK`
  - `GET /q/stg_perm_tok_0001` → `302` → `https://example.com/staging-menu`
  - Owner email login, operator login + RBAC (`403` on bulk-generate), bulk QR generation, assignment, deactivation, reactivation, inventory, clients, analytics, audit logs, and M2M (`/api/internal/tenants/nonexistent/qrs` rejecting human JWT `401` and accepting M2M key `200`) → **ALL PASSED**.

### Real Gmail OTP Staging Delivery Status
- Staging `.env` is ready; **one controlled real Gmail SMTP OTP** to `vajra.techworks@gmail.com` is pending placement of dedicated `QR_SMTP_USERNAME` and `QR_SMTP_PASSWORD` in `/home/ubuntu/apps/vajra-qr-staging/backend/.env` (never committed or passed via CLI).
- **Browser Access Instructions (SSH Tunnel):**
  ```bash
  ssh -L 8444:127.0.0.1:8444 vajra-aws
  ```
  Then open `https://localhost:8444/qr/login`, click **Forgot password?**, click **Send Reset Code**, and enter the 6-digit OTP from `vajra.techworks@gmail.com`.

---

## 4. Automated Test & CI Results
- **Local Backend `pytest`:** **138 passed, 1 skipped** (real Valkey test skipped locally; passed on staging Valkey & CI), **0 failed**.
- **Local `pip check`:** `No broken requirements found.`
- **Frontend Production Build (`VITE_API_URL=/qr-api npm run build`):** Passed (`0` `localhost:8000` matches in `frontend/dist/`).
- **Frontend `npm audit` (full, incl. devDependencies):** **0 vulnerabilities**.
- **GitHub Actions CI (`.github/workflows/ci.yml`):** Configured with 4 jobs: `backend-tests-and-valkey` (real `valkey:8.0-alpine` service), `frontend-build-and-audit`, `secret-and-credential-scan`, and `browser-auth-verification` (Playwright Chromium).

---

## 5. Verified Production Deployment & Rollback Runbook (Blocked Until Approval)

### Production Deployment Commands (After PR Approval & Merge to `main`)
1. **Back up DB, `.env`, systemd unit, and frontend assets:**
   ```bash
   ssh vajra-aws "mkdir -p /home/ubuntu/backups/qr-$(date +%Y%m%d_%H%M%S) && \
     cd /home/ubuntu/apps/vajra-qr/backend && \
     cp .env /home/ubuntu/backups/qr-$(date +%Y%m%d_%H%M%S)/.env.bak && \
     sudo cp -a /var/www/vajra/qr /home/ubuntu/backups/qr-$(date +%Y%m%d_%H%M%S)/frontend_qr_bak && \
     .venv/bin/python -c \"from app.services.backup_service import create_online_backup; b=create_online_backup('qr_system.db'); print(b['filename'], b['sha256'])\" && \
     sqlite3 qr_system.db 'PRAGMA integrity_check;'"
   ```
2. **Pull approved `main` commit and install dependencies into `.venv`:**
   ```bash
   ssh vajra-aws "cd /home/ubuntu/apps/vajra-qr && git pull origin main && cd backend && .venv/bin/pip install -r requirements.txt && .venv/bin/pip check"
   ```
3. **Configure production secrets in `/home/ubuntu/apps/vajra-qr/backend/.env`:**
   Add `QR_OTP_HMAC_SECRET` (independent ≥32-char secret), `QR_VALKEY_URL` (restricted Valkey ACL/DB), `QR_SMTP_HOST=smtp.gmail.com`, `QR_SMTP_PORT=587`, `QR_SMTP_USERNAME`, `QR_SMTP_PASSWORD`, and `QR_SMTP_FROM_EMAIL`.
4. **Migrate existing `admin` (ID=1) to `vajra.techworks@gmail.com` (preserving ID, QR codes, assignments, and audit logs):**
   ```bash
   ssh -t vajra-aws "cd /home/ubuntu/apps/vajra-qr/backend && .venv/bin/python provision_qr_owner.py --email vajra.techworks@gmail.com"
   ```
5. **Update systemd `ExecStart` with `--proxy-headers --forwarded-allow-ips=127.0.0.1`, rebuild frontend to `/var/www/vajra/qr`, and restart `qr-backend`:**
   ```bash
   ssh vajra-aws "cd /home/ubuntu/apps/vajra-qr/frontend && npm ci && VITE_API_URL=/qr-api npm run build && sudo rsync -a --delete dist/ /var/www/vajra/qr/ && sudo systemctl restart qr-backend && curl -fsS http://127.0.0.1:8001/api/health"
   ```

### Safe Code Rollback Procedure
- **Preserve current production `qr_system.db` records** during a normal code rollback—never restore a stale DB merely to roll back application code.
- If rolling back code, keep `token_version` incremented and unauthorized admin accounts disabled so rollback never silently re-enables unauthorized admins or invalidated sessions:
  ```bash
  ssh vajra-aws "sudo systemctl stop qr-backend && \
    cd /home/ubuntu/apps/vajra-qr && git checkout <previous-approved-commit> && \
    sudo rsync -a --delete /home/ubuntu/backups/<timestamp>/frontend_qr_bak/ /var/www/vajra/qr/ && \
    sudo systemctl start qr-backend"
  ```

---

## 6. Remaining Operational Blockers
1. **Staging & Production SMTP Credentials:** Provide dedicated revocable `QR_SMTP_USERNAME` / `QR_SMTP_PASSWORD` on `vajra-aws` to complete the single authorized staging OTP email test.
2. **Production Valkey ACL / DB Isolation:** Provision restricted Valkey credentials for `QR_VALKEY_URL` on `vajra-aws`.
3. **PR #2 Review & Explicit Deployment Approval:** Production deployment remains blocked until CI passes, PR #2 is approved/merged, and explicit deployment approval is given.
