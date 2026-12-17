# VAJRA QR Management System — Secure Administrator Authentication & Email OTP Recovery Implementation Report

**Repository:** `https://github.com/Isha9656/QR_Code.git`  
**Feature Branch:** `feature/qr-secure-admin-recovery` (based on `main` @ `c47e3a4`)  
**Approved QR Owner Identity:** `vajra.techworks@gmail.com`  

---

## 1. Existing QR Authentication Architecture
Prior to this change, the QR Management System (`backend/app/auth.py`, `backend/app/routers/auth.py`, `backend/app/models.py`) used:
- Username-only authentication (`User.username == body.username`) with `bcrypt` password hashing via `passlib`.
- Stateless HS256 JWTs containing `sub`, `role`, `exp`, `jti`, and `iat`.
- Persistent token revocation on logout via the `revoked_tokens` table (`RevokedToken.jti`).
- Session invalidation on password change via `User.password_changed_at` (with a 2-second clock-skew grace window).
- `UserRole` enum (`super_admin`, `admin`, `operator`) and a default `"admin"` account without an email column or email-based password recovery.

---

## 2. Identified Security Gaps
1. **No Email Identity Binding for Administrator:** Any account with `role` in (`admin`, `super_admin`) could exercise full QR admin privileges without verifying ownership against `vajra.techworks@gmail.com`.
2. **No Self-Service Admin Recovery:** Forgotten administrator passwords required direct database/server intervention; no Valkey-backed OTP recovery existed.
3. **Same-Second JWT Invalidation Gap:** A 2-second grace window on `password_changed_at` could allow a JWT issued immediately before a password reset to remain valid briefly.
4. **Admin Escalation / Creation Surface:** `POST /api/auth/users` and `PUT /api/auth/users/{user_id}` checked role strings without enforcing that only `vajra.techworks@gmail.com` may hold `admin` / `super_admin` privileges.

---

## 3. Email Identity Migration Design
- Added nullable unique `email` (`VARCHAR(255)`) and `token_version` (`INTEGER NOT NULL DEFAULT 1`) columns to `users` in [models.py](backend/app/models.py) and [database.py](backend/app/database.py).
- Backward-compatible SQLite migration in `init_db()` adds `email`, `ix_users_email`, and `token_version` safely without touching `qr_codes`, `qr_assignments`, `qr_scan_events`, or `audit_logs`.
- Created [provision_qr_owner.py](backend/provision_qr_owner.py) to interactively migrate/provision `vajra.techworks@gmail.com` while preserving existing user IDs, QR ownership, assignments, client records, and audit relationships (and deactivating any unauthorized admin accounts).

---

## 4. OTP Recovery Implementation
Implemented in [admin_policy.py](backend/app/core/admin_policy.py) and [admin_recovery.py](backend/app/core/admin_recovery.py):
- **Exclusive Owner Enforcement:** `is_approved_qr_admin()` requires `is_active == True`, `role in (SUPER_ADMIN, ADMIN)`, and `email == "vajra.techworks@gmail.com"`. Enforced at login, `get_admin_user`, `get_super_admin_user`, user creation, and role updates.
- **CSPRNG & HMAC-SHA256:** 6-digit OTP generated with `secrets.randbelow(1_000_000)` and stored only as a keyed HMAC-SHA256 digest bound to `qr:auth:v1:password-reset:`, `user.id`, `user.password_hash`, `challenge_id`, and `otp` using `QR_OTP_HMAC_SECRET`.
- **Expiration, Lockout & Cooldown:** 5-minute (`300s`) non-sliding TTL, maximum 5 verification attempts, 60-second resend cooldown (`SET ... NX EX 60`), IP and account rate limits (`_budget` pipeline), and atomic single-use consumption via Valkey `WATCH` / `MULTI` / `EXEC`.
- **Fail-Closed & HTTPS:** Returns `503 Recovery unavailable.` if Valkey, `QR_OTP_HMAC_SECRET` (<32 chars or equal to `SECRET_KEY`), or SMTP fails. `require_https()` enforces TLS (or `X-Forwarded-Proto: https` strictly from `TRUSTED_PROXIES`).
- **Frontend UI:** Added "Forgot password?" and [AdminRecovery.jsx](frontend/src/components/AdminRecovery.jsx) to [LoginPage.jsx](frontend/src/pages/LoginPage.jsx), redirecting back to Sign In after reset without automatic login.

---

## 5. Gmail SMTP Configuration
Implemented in [email_delivery.py](backend/app/core/email_delivery.py):
- Uses `smtplib.SMTP` (`smtp.gmail.com:587`) with mandatory `STARTTLS` and `ssl.create_default_context()`.
- Configured via `QR_SMTP_HOST`, `QR_SMTP_PORT`, `QR_SMTP_USERNAME`, `QR_SMTP_PASSWORD`, and `QR_SMTP_FROM_EMAIL`.
- Recipient is hardcoded to `vajra.techworks@gmail.com` for admin recovery.
- Email subject: `VAJRA QR Management — Administrator Password Reset`, with body explicitly identifying **VAJRA QR Management System (`/qr/`)**.
- Transport exceptions are caught and replaced with a generic `RuntimeError("Email delivery unavailable")` so credentials and OTPs are never leaked.

---

## 6. Valkey Isolation
Implemented in [valkey_store.py](backend/app/core/valkey_store.py):
- Dedicated environment variable `QR_VALKEY_URL` (separate DB index or dedicated Valkey instance/ACL user from main VAJRA).
- Isolated key namespaces:
  - `qr:auth:v1:login:*`
  - `qr:auth:v1:password-reset:*`
- Independent `QR_OTP_HMAC_SECRET` ensures a main VAJRA OTP can never reset a QR account and vice versa.

---

## 7. JWT Invalidation
- Every JWT now includes `"tv"` (`user.token_version`).
- On OTP password reset (`admin_recovery.py`) or admin password reset (`reset_user_password`), `user.token_version` is incremented atomically alongside `user.password_changed_at = datetime.utcnow()`.
- `get_current_user()` in [auth.py](backend/app/auth.py) rejects any token whose `tv` does not match `user.token_version` (immediately invalidating all existing QR sessions, even within the same second).

---

## 8. Changed & Added Files
- **Backend Core & Auth:** `backend/app/core/admin_policy.py`, `backend/app/core/admin_recovery.py`, `backend/app/core/email_delivery.py`, `backend/app/core/valkey_store.py`, `backend/app/auth.py`, `backend/app/config.py`, `backend/app/database.py`, `backend/app/main.py`, `backend/app/models.py`, `backend/app/schemas.py`, `backend/app/routers/auth.py`, `backend/provision_qr_owner.py`, `backend/requirements.txt`, `backend/.env.example`
- **Frontend:** `frontend/src/components/AdminRecovery.jsx`, `frontend/src/pages/LoginPage.jsx`, `frontend/src/services/api.js`
- **Tests & Docs:** `backend/tests/test_qr_admin_recovery.py`, updated admin test fixtures (`email="vajra.techworks@gmail.com"`) across existing backend test files, `VAJRA_QR_AUTH_RECOVERY_IMPLEMENTATION_REPORT.md`

---

## 9. Database Migration Procedure
1. **Stop `qr-backend`** (only during production cutover window): `sudo systemctl stop qr-backend`
2. **Create verified SQLite backup:**
   ```bash
   cd /home/ubuntu/apps/vajra-qr/backend
   ./venv/bin/python -c "from app.services.backup_service import create_online_backup; print(create_online_backup('qr_system.db'))"
   ```
3. **Run schema migration & owner provisioning:**
   ```bash
   ./venv/bin/python provision_qr_owner.py --email vajra.techworks@gmail.com
   ```
4. **Verify database integrity:** `sqlite3 qr_system.db "PRAGMA integrity_check;"`

---

## 10. Backup & Rollback Procedure
- **Before any production change:** Back up `/home/ubuntu/apps/vajra-qr/backend/qr_system.db`, `/home/ubuntu/apps/vajra-qr/backend/.env`, and `/etc/systemd/system/qr-backend.service`.
- **Rollback:**
  1. `sudo systemctl stop qr-backend`
  2. Restore DB via `./venv/bin/python restore_database.py backups/<backup_file>.db`
  3. `git checkout main` (or previous release commit) and rebuild frontend if needed
  4. `sudo systemctl start qr-backend`

---

## 11. Full Test Results
- **Backend pytest (`cd backend && venv/bin/python -m pytest -q`):** **137 passed, 0 failed** (20.23s) — includes all existing QR lifecycle, Phase 1–4, client management, reverse-proxy, Stage 2B M2M tests, and 6 new test suites in `test_qr_admin_recovery.py` covering owner login, unauthorized email rejection, escalation rejection, OTP lifecycle/expiry/lockout/cooldown/replay/concurrency, JWT invalidation, VAJRA-to-QR isolation, SMTP/Valkey fail-closed behavior, HTTPS enforcement, and legacy DB migration.
- **Backend dependency check (`venv/bin/pip check`):** `No broken requirements found.`
- **Frontend production build (`cd frontend && VITE_API_URL=/qr-api npm run build`):** Succeeded (`dist/index.html`, `dist/assets/index-Mt1HuEAi.css`, `dist/assets/index-Id1SpFzj.js`).
- **Production `localhost:8000` scan (`grep -rn "localhost:8000" frontend/dist/`):** 0 matches.
- **Frontend dependency audit (`npm audit --omit=dev`):** `found 0 vulnerabilities`.

---

## 12. Isolated Staging Instructions (EC2 `vajra-aws`)
Read-only inspection of `vajra-aws` confirmed:
- **Resources:** 1.9 GiB RAM (1.1 GiB available) + 2.0 GiB swap; 13 GiB free disk.
- **Occupied ports:** `8000` (vajra-api), `8001` (qr-backend), `8100` (vajra staging), `6379` (valkey), `6380` (staging valkey), `8443` (staging nginx), `3001` (vajra-contact).

To run an **isolated QR staging environment** without touching production or VAJRA staging:
1. Start an isolated staging Valkey instance on `127.0.0.1:6381` (e.g., `valkey-server --port 6381 --bind 127.0.0.1 --daemonize yes --dir /tmp/qr-staging-valkey --requirepass <STAGING_VALKEY_PASS>`).
2. Copy code to `/home/ubuntu/apps/vajra-qr-staging` with a synthetic SQLite DB (`DATABASE_URL=sqlite:///./qr_staging.db`), independent `SECRET_KEY`, independent `QR_OTP_HMAC_SECRET`, `QR_VALKEY_URL=redis://:<STAGING_VALKEY_PASS>@127.0.0.1:6381/0`, and `ENVIRONMENT=staging`.
3. Run Uvicorn on `127.0.0.1:8002` and a temporary local TLS proxy (e.g., `nginx` or `caddy` on `127.0.0.1:8444` with a self-signed cert).
4. Access privately via SSH tunnel: `ssh -L 8444:127.0.0.1:8444 vajra-aws` -> `https://localhost:8444/qr/`.

---

## 13. Exact AWS Production Deployment Commands (Do Not Run Until Approved)
```bash
# 1. Backup existing QR DB and .env on vajra-aws
ssh vajra-aws "cd /home/ubuntu/apps/vajra-qr/backend && cp .env .env.bak.$(date +%Y%m%d_%H%M%S) && ./venv/bin/python -c \"from app.services.backup_service import create_online_backup; print(create_online_backup('qr_system.db'))\""

# 2. Pull merged main branch and install dependencies
ssh vajra-aws "cd /home/ubuntu/apps/vajra-qr && git pull origin main && cd backend && ./venv/bin/pip install -r requirements.txt"

# 3. Add QR_OTP_HMAC_SECRET, QR_VALKEY_URL, QR_SMTP_* to /home/ubuntu/apps/vajra-qr/backend/.env

# 4. Provision / migrate QR owner account (vajra.techworks@gmail.com)
ssh -t vajra-aws "cd /home/ubuntu/apps/vajra-qr/backend && ./venv/bin/python provision_qr_owner.py --email vajra.techworks@gmail.com"

# 5. Rebuild and deploy frontend to /var/www/vajra/qr
ssh vajra-aws "cd /home/ubuntu/apps/vajra-qr/frontend && npm ci && VITE_API_URL=/qr-api npm run build && sudo rsync -a --delete dist/ /var/www/vajra/qr/"

# 6. Restart qr-backend and verify health
ssh vajra-aws "sudo systemctl restart qr-backend && curl -fsS http://127.0.0.1:8001/api/health"
```

---

## 14. Remaining Operational Blockers
1. **Production `.env` Secrets:** `QR_OTP_HMAC_SECRET`, dedicated `QR_VALKEY_URL` (with Valkey ACL/DB isolation), and `QR_SMTP_USERNAME` / `QR_SMTP_PASSWORD` must be populated in `/home/ubuntu/apps/vajra-qr/backend/.env` before cutover.
2. **Real Staging OTP Approval:** Explicit approval is required before triggering a live Gmail SMTP OTP test in staging.
3. **PR Review & Production Cutover Approval:** Draft PR must be reviewed and merged before deploying to `vajra-aws`.
