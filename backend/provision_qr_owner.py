#!/usr/bin/env python3
"""
Interactive QR Owner Provisioning & Migration CLI.

Safely provisions or migrates the exclusive QR administrator account
(vajra.techworks@gmail.com) while preserving existing account IDs,
QR ownership, assignments, client records, and audit relationships.
"""

import argparse
import getpass
import json
import sys
from datetime import datetime
from pathlib import Path

from app.auth import hash_password
from app.config import get_settings
from app.core.admin_policy import APPROVED_QR_OWNER_EMAIL
from app.database import SessionLocal, init_db
from app.models import AuditLog, User, UserRole
from app.services.backup_service import create_online_backup


def _validate_password(pw: str) -> str | None:
    if len(pw.strip()) < 12:
        return "Password must be at least 12 non-padding characters."
    if not any(c.isupper() for c in pw):
        return "Password must contain at least one uppercase letter."
    if not any(c.islower() for c in pw):
        return "Password must contain at least one lowercase letter."
    if not any(c.isdigit() for c in pw):
        return "Password must contain at least one number."
    if not any(c in "!@#$%^&*()-_=+[]{}|;:,.<>?/`~" for c in pw):
        return "Password must contain at least one special character."
    if pw == "admin123":
        return "Password cannot be the legacy default 'admin123'."
    return None


def provision_owner(
    *,
    email: str = APPROVED_QR_OWNER_EMAIL,
    password: str | None = None,
    require_change: bool = False,
    skip_backup: bool = False,
) -> int:
    normalized = (email or "").strip().lower()
    if normalized != APPROVED_QR_OWNER_EMAIL:
        print(f"[ERROR] Unauthorized owner email. Only {APPROVED_QR_OWNER_EMAIL} is permitted.", file=sys.stderr)
        return 1

    init_db()

    if not skip_backup:
        try:
            db_url = get_settings().DATABASE_URL
            if db_url.startswith("sqlite:///"):
                db_path = db_url.replace("sqlite:///", "", 1)
                if Path(db_path).exists():
                    backup_info = create_online_backup(db_path)
                    print(f"[+] Pre-migration backup created: {backup_info.get('filename')}")
        except Exception as exc:
            print(f"[!] Backup warning (continuing if DB not yet created): {exc}")

    if password is None:
        pw1 = getpass.getpass(f"Enter strong password for {APPROVED_QR_OWNER_EMAIL} (min 12 chars): ")
        pw2 = getpass.getpass("Confirm password: ")
        if pw1 != pw2:
            print("[ERROR] Passwords do not match.", file=sys.stderr)
            return 1
        password = pw1

    err = _validate_password(password)
    if err:
        print(f"[ERROR] {err}", file=sys.stderr)
        return 1

    db = SessionLocal()
    try:
        owner = (
            db.query(User)
            .filter((User.email == APPROVED_QR_OWNER_EMAIL) | (User.username == "admin"))
            .order_by(User.id.asc())
            .first()
        )

        # Deactivate any unauthorized admin/super_admin accounts that do not match the approved owner email
        unauthorized_admins = (
            db.query(User)
            .filter(
                User.role.in_([UserRole.ADMIN, UserRole.SUPER_ADMIN]),
                User.id != (owner.id if owner else -1),
            )
            .all()
        )
        for ua in unauthorized_admins:
            if (ua.email or "").strip().lower() != APPROVED_QR_OWNER_EMAIL:
                ua.is_active = False
                ua.token_version = (ua.token_version or 1) + 1
                print(f"[!] Deactivated unauthorized admin account id={ua.id} username={ua.username}")

        if owner is None:
            owner = User(
                username="admin",
                email=APPROVED_QR_OWNER_EMAIL,
                password_hash=hash_password(password),
                display_name="VAJRA QR Administrator",
                role=UserRole.SUPER_ADMIN,
                is_active=True,
                must_change_password=require_change,
                password_changed_at=datetime.utcnow(),
                token_version=1,
            )
            db.add(owner)
            db.flush()
            action = "provision_qr_owner"
            print(f"[+] Created QR owner account id={owner.id} ({APPROVED_QR_OWNER_EMAIL})")
        else:
            owner.email = APPROVED_QR_OWNER_EMAIL
            owner.role = UserRole.SUPER_ADMIN
            owner.is_active = True
            owner.password_hash = hash_password(password)
            owner.must_change_password = require_change
            owner.password_changed_at = datetime.utcnow()
            owner.token_version = (owner.token_version or 1) + 1
            owner.failed_login_attempts = 0
            owner.locked_until = None
            action = "migrate_qr_owner"
            print(f"[+] Migrated existing admin id={owner.id} (username={owner.username}) to {APPROVED_QR_OWNER_EMAIL}")

        db.add(
            AuditLog(
                user_id=owner.id,
                action=action,
                entity_type="user",
                entity_id=owner.id,
                status="success",
                details=json.dumps({"owner_email": APPROVED_QR_OWNER_EMAIL}),
            )
        )
        db.commit()
        print("[+] Owner provisioning completed successfully.")
        return 0
    finally:
        db.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Provision or migrate the exclusive VAJRA QR Administrator account.")
    parser.add_argument("--email", default=APPROVED_QR_OWNER_EMAIL, help="Approved QR owner email")
    parser.add_argument("--require-change", action="store_true", help="Force password change on next login")
    parser.add_argument("--skip-backup", action="store_true", help="Skip pre-migration SQLite backup")
    args = parser.parse_args()
    return provision_owner(
        email=args.email,
        require_change=args.require_change,
        skip_backup=args.skip_backup,
    )


if __name__ == "__main__":
    raise SystemExit(main())
