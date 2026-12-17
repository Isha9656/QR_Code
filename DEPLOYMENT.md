# Production Deployment & Security Operations Guide
## Internal QR Management System

This document outlines the operational procedures for deploying, securing, backing up, and maintaining the **Internal QR Management System** in a production environment.

---

## 1. Security Architecture & Deployment Requirements

### Critical Requirements:
1. **HTTPS is Mandatory for Mobile Camera Access**:
   Modern mobile browsers (Chrome on Android, Safari on iOS) strictly block WebRTC camera access (`navigator.mediaDevices.getUserMedia`) over plain HTTP on non-localhost addresses (e.g. `http://192.168.x.x`). A valid TLS/SSL certificate is required for field operators scanning QR codes via mobile cameras.
2. **Environment Variable Security**:
   Ensure `ENVIRONMENT=production` and generate a cryptographically strong `SECRET_KEY` using:
   ```bash
   python3 -c "import secrets; print(secrets.token_hex(32))"
   ```
   The backend will refuse to start if the default development secret is detected in production mode.
3. **Mandatory Initial Admin Password & Password Replacement**:
   In production, `INITIAL_ADMIN_PASSWORD` must be set to a secure password (minimum 10 characters, not `admin123`) before first startup. On initial startup, the default administrator account (`admin`) is created with `must_change_password=True`. Until changed via `/api/auth/change-password`, all normal operations are rejected with `HTTP 403 Forbidden`.
4. **Port Isolation (Coexistence with VAJRA Platform)**:
   The existing VAJRA Platform uses port `8000`. The QR backend runs independently on `127.0.0.1:8001` via the `qr-backend` systemd service and never touches port `8000`.

---

## 2. Ubuntu 24.04 AWS Production Deployment

### A. Directory & Backend Setup (`127.0.0.1:8001`)
```bash
sudo mkdir -p /var/www/qr-system
sudo chown -R $USER:$USER /var/www/qr-system
cd /var/www/qr-system
git clone https://github.com/Isha9656/QR_Code.git .

# Backend virtual environment
cd /var/www/qr-system/backend
python3 -m venv venv
./venv/bin/pip install --upgrade pip
./venv/bin/pip install -r requirements.txt

# Configure production environment (do NOT commit .env)
cp .env.example .env
chmod 600 .env
```

Edit `/var/www/qr-system/backend/.env`:
```env
ENVIRONMENT=production
BASE_URL=https://your-domain.com
DATABASE_URL=sqlite:///./qr_system.db
SECRET_KEY=<generated-64-hex-char-secret>
INITIAL_ADMIN_PASSWORD=<strong-initial-password-12-plus-chars>
CORS_ORIGINS=https://your-domain.com
INTERNAL_SERVICE_ENABLED=true
INTERNAL_SERVICE_KEY=<generated-m2m-secret>
ALLOWED_DESTINATION_DOMAINS=vrajaai.com
```

### B. Independent Systemd Service (`qr-backend`)
Create `/etc/systemd/system/qr-backend.service`:
```ini
[Unit]
Description=Internal QR Management System Backend (FastAPI)
After=network.target

[Service]
Type=simple
User=www-data
Group=www-data
WorkingDirectory=/var/www/qr-system/backend
EnvironmentFile=/var/www/qr-system/backend/.env
ExecStart=/var/www/qr-system/backend/venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8001 --workers 2
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

Enable and start `qr-backend`:
```bash
sudo chown -R www-data:www-data /var/www/qr-system/backend
sudo systemctl daemon-reload
sudo systemctl enable qr-backend
sudo systemctl start qr-backend
sudo systemctl status qr-backend
```

### C. Frontend Build (`/var/www/qr-system/frontend/dist`)
```bash
cd /var/www/qr-system/frontend
npm ci
VITE_API_URL=/qr-api npm run build
```
The production static bundle is built to `/var/www/qr-system/frontend/dist` with Vite `base: '/qr/'` and React `BrowserRouter basename="/qr"`.

### D. Nginx Reverse Proxy Configuration (HTTPS)
Add the following location blocks to your existing Nginx server block (preserving VAJRA Platform routes on port `8000`):
```nginx
    # QR Frontend SPA under /qr/
    location = /qr {
        return 301 /qr/;
    }

    location /qr/ {
        alias /var/www/qr-system/frontend/dist/;
        try_files $uri $uri/ /qr/index.html;
    }

    # QR Backend API reverse proxy (/qr-api/ -> 127.0.0.1:8001/)
    location /qr-api/ {
        proxy_pass http://127.0.0.1:8001/;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    # Public QR Redirect Route (/q/{token})
    location /q/ {
        proxy_pass http://127.0.0.1:8001/q/;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
```

Reload Nginx after testing configuration:
```bash
sudo nginx -t && sudo systemctl reload nginx
```

---

## 3. Database Disaster Recovery & Backup Guide

### A. Live Online Backups
* **Method**: SQLite Online Backup API (`sqlite3.Connection.backup()`).
* **Safety**: Backups can be triggered while the application is running without file locking or transaction corruption.
* **Triggering Backups**:
  - **Via UI**: Navigate to **Settings > Database Disaster Recovery** and click **Create Live Backup**.
  - **Via API**: `POST /api/admin/backups` (Admin role required).
  - **Stored Location**: `backend/backups/qr_system_backup_YYYYMMDD_HHMMSS.db`.

### B. Offline Restoration Procedure
In the event of database corruption or hardware recovery:

1. **Stop Application Services**:
   ```cmd
   stop.bat
   ```
   *(Or on Linux: `sudo systemctl stop qr-backend qr-frontend`)*

2. **Execute the Restore Utility**:
   ```cmd
   restore.bat
   ```
   *Or via command line:*
   ```bash
   python backend/restore_database.py backend/backups/qr_system_backup_YYYYMMDD_HHMMSS.db
   ```

3. **Restoration Safety Sequence**:
   - The restore tool validates the source backup file (`PRAGMA integrity_check`).
   - A safety snapshot of the active database is created automatically (`qr_system.db.pre_restore_YYYYMMDD_HHMMSS.bak`).
   - Obsolete SQLite journal/WAL/SHM files are removed.
   - The backup file is restored atomically using `os.replace`.
   - Post-restore verification is executed.

4. **Restart Services**:
   ```cmd
   run.bat
   ```

---

## 4. SQLite vs. PostgreSQL Migration Guide

The system currently uses SQLite with declarative SQLAlchemy models.

### When SQLite is Recommended:
* Single-server internal company deployment.
* Up to 50 concurrent operators and 500,000 QR codes.
* WAL mode enabled (`PRAGMA journal_mode=WAL`).

### When to Migrate to PostgreSQL:
* Multi-server deployment with load balancing.
* Concurrent high-throughput writes exceeding 100 assignments/second.
* Centralized enterprise database clustering.

### How to Migrate:
1. Update `DATABASE_URL` in `.env`:
   ```bash
   DATABASE_URL=postgresql://qr_user:PASSWORD@postgres.internal:5432/qr_system
   ```
2. Install PostgreSQL driver: `pip install psycopg2-binary`.
3. Run `init_db()` to automatically generate tables and indexes in PostgreSQL.
