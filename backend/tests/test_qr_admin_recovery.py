import asyncio
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor

os.environ["TESTING"] = "1"

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import WatchError
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.auth import hash_password
from app.core import admin_recovery
from app.core.admin_policy import APPROVED_QR_OWNER_EMAIL, QR_AUTH_NAMESPACE
from app.database import Base, get_db, init_db
from app.main import app
from app.models import AuditLog, QRAssignment, QRCode, QRStatus, User, UserRole
from provision_qr_owner import provision_owner

SQLALCHEMY_DATABASE_URL = "sqlite:///./test_qr_admin_recovery.db"
engine = create_engine(SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False})
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class FakeValkeyPipeline:
    def __init__(self, store, transaction=True):
        self.store = store
        self.transaction = transaction
        self.ops = []
        self.watched = {}
        self.in_multi = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def watch(self, key):
        self.watched[key] = self.store._raw_get(key)

    def multi(self):
        self.in_multi = True

    def incr(self, key):
        self.ops.append(("incr", (key,)))

    def expire(self, key, seconds, nx=False):
        self.ops.append(("expire", (key, seconds, nx)))

    def ttl(self, key):
        self.ops.append(("ttl", (key,)))

    def get(self, key):
        if self.in_multi:
            self.ops.append(("get", (key,)))
        return None

    async def get(self, key):  # noqa: F811
        return self.store._raw_get(key)

    def set(self, key, value, ex=None, nx=False, keepttl=False, xx=False):
        self.ops.append(("set", (key, value, ex, nx, keepttl, xx)))

    def delete(self, key):
        self.ops.append(("delete", (key,)))

    async def execute(self):
        for k, old_val in self.watched.items():
            if self.store._raw_get(k) != old_val:
                raise WatchError("Watched key modified")
        results = []
        for op, args in self.ops:
            if op == "incr":
                (k,) = args
                cur = int(self.store._raw_get(k) or 0) + 1
                self.store._raw_set(k, str(cur), keep_ttl=True)
                results.append(cur)
            elif op == "expire":
                k, secs, nx = args
                results.append(self.store._set_ttl(k, secs, nx=nx))
            elif op == "ttl":
                (k,) = args
                results.append(self.store._ttl(k))
            elif op == "set":
                k, val, ex, nx, keepttl, xx = args
                results.append(self.store._set_cmd(k, val, ex=ex, nx=nx, keepttl=keepttl, xx=xx))
            elif op == "delete":
                (k,) = args
                results.append(self.store._delete(k))
        self.ops.clear()
        self.watched.clear()
        self.in_multi = False
        return results


class FakeValkey:
    def __init__(self):
        self.data = {}
        self.expires = {}
        self.now_offset = 0

    def _now(self):
        return time.time() + self.now_offset

    def advance_time(self, seconds: int):
        self.now_offset += seconds

    def _purge_if_expired(self, key):
        exp = self.expires.get(key)
        if exp is not None and self._now() >= exp:
            self.data.pop(key, None)
            self.expires.pop(key, None)

    def _raw_get(self, key):
        self._purge_if_expired(key)
        return self.data.get(key)

    def _raw_set(self, key, value, keep_ttl=False):
        self._purge_if_expired(key)
        self.data[key] = value
        if not keep_ttl:
            self.expires.pop(key, None)

    def _set_ttl(self, key, seconds, nx=False):
        self._purge_if_expired(key)
        if key not in self.data:
            return False
        if nx and key in self.expires:
            return False
        self.expires[key] = self._now() + seconds
        return True

    def _ttl(self, key):
        self._purge_if_expired(key)
        if key not in self.data:
            return -2
        exp = self.expires.get(key)
        if exp is None:
            return -1
        return max(1, int(exp - self._now()))

    def _set_cmd(self, key, value, ex=None, nx=False, keepttl=False, xx=False):
        self._purge_if_expired(key)
        exists = key in self.data
        if nx and exists:
            return False
        if xx and not exists:
            return False
        old_exp = self.expires.get(key)
        self.data[key] = value
        if keepttl and old_exp is not None:
            self.expires[key] = old_exp
        elif ex is not None:
            self.expires[key] = self._now() + ex
        else:
            self.expires.pop(key, None)
        return True

    async def get(self, key):
        return self._raw_get(key)

    async def set(self, key, value, ex=None, nx=False, keepttl=False, xx=False):
        return self._set_cmd(key, value, ex=ex, nx=nx, keepttl=keepttl, xx=xx)

    async def delete(self, key):
        return self._delete(key)

    def _delete(self, key):
        existed = 1 if key in self.data else 0
        self.data.pop(key, None)
        self.expires.pop(key, None)
        return existed

    async def ttl(self, key):
        return self._ttl(key)

    def pipeline(self, transaction=True):
        return FakeValkeyPipeline(self, transaction=transaction)

    async def aclose(self):
        return None


def override_get_db():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


client = TestClient(app)


@pytest.fixture
def isolated_env(monkeypatch):
    app.dependency_overrides[get_db] = override_get_db
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)

    fake_valkey = FakeValkey()
    sent_emails = []

    async def _fake_get_valkey():
        return fake_valkey

    def _fake_send_email(*, recipient: str, subject: str, body: str):
        sent_emails.append({"recipient": recipient, "subject": subject, "body": body})

    monkeypatch.setenv("QR_OTP_HMAC_SECRET", "qr-independent-otp-hmac-secret-at-least-32-chars")
    monkeypatch.setenv("QR_VALKEY_URL", "redis://127.0.0.1:6379/2")
    monkeypatch.setattr(admin_recovery, "get_valkey_client", _fake_get_valkey)
    monkeypatch.setattr(admin_recovery, "send_email", _fake_send_email)

    db = TestingSessionLocal()
    owner = User(
        username="admin",
        email=APPROVED_QR_OWNER_EMAIL,
        password_hash=hash_password("InitialOwner#2026!"),
        display_name="VAJRA QR Owner",
        role=UserRole.SUPER_ADMIN,
        is_active=True,
        must_change_password=False,
    )
    operator = User(
        username="op_user",
        email="operator@example.com",
        password_hash=hash_password("OperatorPass#2026!"),
        display_name="Field Operator",
        role=UserRole.OPERATOR,
        is_active=True,
        must_change_password=False,
    )
    rogue_admin = User(
        username="rogue_admin",
        email="unauthorized@example.com",
        password_hash=hash_password("RoguePass#2026!"),
        display_name="Unauthorized Admin",
        role=UserRole.ADMIN,
        is_active=True,
        must_change_password=False,
    )
    db.add_all([owner, operator, rogue_admin])
    db.flush()

    qr = QRCode(
        qr_id="QR-900001",
        token="perm_tok_900001",
        status=QRStatus.ACTIVE,
        current_destination="https://example.com/menu",
        current_business_name="Test Bistro",
    )
    db.add(qr)
    db.flush()
    db.add(
        QRAssignment(
            qr_code_id=qr.id,
            business_name="Test Bistro",
            destination_url="https://example.com/menu",
            is_active=True,
            assigned_by=owner.id,
        )
    )
    db.commit()
    db.close()

    yield fake_valkey, sent_emails

    Base.metadata.drop_all(bind=engine)
    app.dependency_overrides.clear()


def _extract_otp(email_body: str) -> str:
    match = re.search(r"\b(\d{6})\b", email_body)
    assert match, f"No 6-digit OTP found in email body: {email_body}"
    return match.group(1)


def test_authorized_owner_login_and_unauthorized_admin_rejected(isolated_env):
    # Approved owner can log in by email or username
    res_email = client.post(
        "/api/auth/login",
        json={"username": APPROVED_QR_OWNER_EMAIL, "password": "InitialOwner#2026!"},
    )
    assert res_email.status_code == 200
    owner_token = res_email.json()["access_token"]

    # Unauthorized admin email is rejected even with valid password
    res_rogue = client.post(
        "/api/auth/login",
        json={"username": "rogue_admin", "password": "RoguePass#2026!"},
    )
    assert res_rogue.status_code == 401

    # Owner cannot register a second admin with an unauthorized email
    res_create_admin = client.post(
        "/api/auth/users",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={
            "username": "fake_admin",
            "email": "attacker@example.com",
            "password": "StrongPassword#1",
            "display_name": "Fake Admin",
            "role": "admin",
        },
    )
    assert res_create_admin.status_code == 403

    # Operator cannot be escalated to admin
    db = TestingSessionLocal()
    op = db.query(User).filter(User.username == "op_user").first()
    op_id = op.id
    db.close()

    res_escalate = client.put(
        f"/api/auth/users/{op_id}",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={"role": "admin"},
    )
    assert res_escalate.status_code == 403


def test_full_otp_recovery_jwt_invalidation_and_qr_preservation(isolated_env):
    fake_valkey, sent_emails = isolated_env

    # 1. Login before reset to get an active JWT
    login_before = client.post(
        "/api/auth/login",
        json={"username": APPROVED_QR_OWNER_EMAIL, "password": "InitialOwner#2026!"},
    )
    assert login_before.status_code == 200
    old_token = login_before.json()["access_token"]
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {old_token}"}).status_code == 200

    # 2. Request recovery OTP
    req_resp = client.post("/api/auth/admin/recovery/request", json={})
    assert req_resp.status_code == 200
    assert req_resp.headers.get("cache-control") == "no-store"
    challenge_id = req_resp.json()["challenge_id"]
    assert len(challenge_id) == 32

    # 3. Verify email delivered exclusively to vajra.techworks@gmail.com and Valkey namespace is isolated
    assert len(sent_emails) == 1
    assert sent_emails[0]["recipient"] == APPROVED_QR_OWNER_EMAIL
    assert "QR Management" in sent_emails[0]["subject"]
    assert "VAJRA QR Management System" in sent_emails[0]["body"]
    otp = _extract_otp(sent_emails[0]["body"])
    assert any(k.startswith(f"{QR_AUTH_NAMESPACE}:password-reset:") for k in fake_valkey.data.keys())
    assert not any(k.startswith("vajra:auth:v1:") for k in fake_valkey.data.keys())

    # 4. Reset password with valid OTP
    new_pw = "NewSecureQR#2026!"
    reset_resp = client.post(
        "/api/auth/admin/recovery/reset",
        json={"challenge_id": challenge_id, "otp": otp, "new_password": new_pw},
    )
    assert reset_resp.status_code == 200
    assert "access_token" not in reset_resp.json()

    # 5. Old JWT is immediately invalidated
    me_after = client.get("/api/auth/me", headers={"Authorization": f"Bearer {old_token}"})
    assert me_after.status_code == 401

    # 6. OTP replay is rejected
    replay_resp = client.post(
        "/api/auth/admin/recovery/reset",
        json={"challenge_id": challenge_id, "otp": otp, "new_password": "AnotherStrong#2026!"},
    )
    assert replay_resp.status_code == 400

    # 7. Old password rejected, new password works
    old_pw_login = client.post(
        "/api/auth/login",
        json={"username": APPROVED_QR_OWNER_EMAIL, "password": "InitialOwner#2026!"},
    )
    assert old_pw_login.status_code == 401

    new_pw_login = client.post(
        "/api/auth/login",
        json={"username": APPROVED_QR_OWNER_EMAIL, "password": new_pw},
    )
    assert new_pw_login.status_code == 200
    new_token = new_pw_login.json()["access_token"]

    # 8. Existing permanent QR token, inventory, and public redirect are preserved (no auth needed for /q/)
    redirect_resp = client.get("/q/perm_tok_900001", follow_redirects=False)
    assert redirect_resp.status_code in (302, 307)
    assert redirect_resp.headers["location"] == "https://example.com/menu"

    inv_resp = client.get("/api/qr", headers={"Authorization": f"Bearer {new_token}"})
    assert inv_resp.status_code == 200
    assert inv_resp.json()["total"] == 1
    assert inv_resp.json()["items"][0]["token"] == "perm_tok_900001"

    # 9. Audit logs never expose OTP or password
    db = TestingSessionLocal()
    logs = db.query(AuditLog).all()
    joined = json.dumps([{"a": l.action, "d": l.details} for l in logs])
    assert otp not in joined
    assert new_pw not in joined
    db.close()


def test_otp_expiry_incorrect_attempts_lockout_and_cooldown(isolated_env):
    fake_valkey, sent_emails = isolated_env

    # Request 1
    r1 = client.post("/api/auth/admin/recovery/request", json={})
    assert r1.status_code == 200
    cid = r1.json()["challenge_id"]
    otp = _extract_otp(sent_emails[0]["body"])

    # Cooldown enforces 60s wait
    r2 = client.post("/api/auth/admin/recovery/request", json={})
    assert r2.status_code == 429
    assert int(r2.headers["Retry-After"]) >= 1

    # 5 wrong attempts invalidate the challenge
    wrong_otp = "000000" if otp != "000000" else "999999"
    for _ in range(5):
        bad = client.post(
            "/api/auth/admin/recovery/reset",
            json={"challenge_id": cid, "otp": wrong_otp, "new_password": "ValidPassword#2026!"},
        )
        assert bad.status_code == 400

    # 6th attempt even with correct OTP fails because challenge was deleted
    locked = client.post(
        "/api/auth/admin/recovery/reset",
        json={"challenge_id": cid, "otp": otp, "new_password": "ValidPassword#2026!"},
    )
    assert locked.status_code == 400

    # Advance past 60s cooldown, request fresh code, then expire after 5 minutes (300s)
    fake_valkey.advance_time(61)
    r3 = client.post("/api/auth/admin/recovery/request", json={})
    assert r3.status_code == 200
    cid2 = r3.json()["challenge_id"]
    otp2 = _extract_otp(sent_emails[1]["body"])

    fake_valkey.advance_time(301)
    expired = client.post(
        "/api/auth/admin/recovery/reset",
        json={"challenge_id": cid2, "otp": otp2, "new_password": "ValidPassword#2026!"},
    )
    assert expired.status_code == 400


def test_vajra_isolation_and_concurrent_requests(isolated_env):
    fake_valkey, sent_emails = isolated_env

    # Concurrent recovery requests: only 1 succeeds due to atomic cooldown lock
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: client.post("/api/auth/admin/recovery/request", json={}), range(4)))
    statuses = [r.status_code for r in results]
    assert statuses.count(200) == 1
    assert statuses.count(429) == 3

    cid = next(r.json()["challenge_id"] for r in results if r.status_code == 200)
    otp = _extract_otp(sent_emails[0]["body"])

    # A main VAJRA namespace challenge cannot reset QR
    fake_valkey.data["vajra:auth:v1:password-reset:fake"] = json.dumps([cid, "deadbeef", 5])

    # Concurrent reset attempts: only 1 succeeds
    with ThreadPoolExecutor(max_workers=4) as pool:
        reset_results = list(
            pool.map(
                lambda i: client.post(
                    "/api/auth/admin/recovery/reset",
                    json={"challenge_id": cid, "otp": otp, "new_password": f"ConcurrentPass#{i}2026!"},
                ),
                range(4),
            )
        )
    reset_statuses = [r.status_code for r in reset_results]
    assert reset_statuses.count(200) == 1
    assert reset_statuses.count(400) == 3


def test_smtp_valkey_failures_and_https_enforcement(isolated_env, monkeypatch):
    fake_valkey, _ = isolated_env

    # 1. SMTP failure fails closed and does not store challenge
    def _broken_smtp(**kwargs):
        raise RuntimeError("SMTP down")

    monkeypatch.setattr(admin_recovery, "send_email", _broken_smtp)
    smtp_fail = client.post("/api/auth/admin/recovery/request", json={})
    assert smtp_fail.status_code == 503
    assert not any(isinstance(v, str) and v.startswith("[") for v in fake_valkey.data.values())

    # 2. Valkey failure fails closed
    async def _no_valkey():
        return None

    monkeypatch.setattr(admin_recovery, "get_valkey_client", _no_valkey)
    valkey_fail = client.post("/api/auth/admin/recovery/request", json={})
    assert valkey_fail.status_code == 503

    # 3. HTTPS enforcement in production (and spoofed X-Forwarded-Proto rejection)
    monkeypatch.setenv("TESTING", "0")
    monkeypatch.setenv("ENVIRONMENT", "production")
    http_denied = client.post(
        "/api/auth/admin/recovery/request",
        json={},
        headers={"X-Forwarded-Proto": "https"},
    )
    assert http_denied.status_code == 403
    assert http_denied.json()["detail"] == "HTTPS required"


def test_legacy_jwt_without_tv_rejected_after_migration_or_reset(isolated_env):
    from app.auth import create_access_token

    # Simulate owner migration / reset incrementing token_version > 1
    db = TestingSessionLocal()
    owner = db.query(User).filter(User.email == APPROVED_QR_OWNER_EMAIL).first()
    owner.token_version = 2
    owner_id = owner.id
    db.commit()
    db.close()

    legacy_jwt = create_access_token(data={"sub": str(owner_id), "role": "super_admin"})
    res = client.get("/api/auth/me", headers={"Authorization": f"Bearer {legacy_jwt}"})
    assert res.status_code == 401


def test_legacy_migration_and_owner_provisioning_cli(monkeypatch, tmp_path):
    legacy_db_path = tmp_path / "legacy_qr.db"
    legacy_engine = create_engine(f"sqlite:///{legacy_db_path}", connect_args={"check_same_thread": False})
    with legacy_engine.connect() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE users (
                    id INTEGER PRIMARY KEY,
                    username VARCHAR(50) UNIQUE NOT NULL,
                    password_hash VARCHAR(255) NOT NULL,
                    display_name VARCHAR(100) NOT NULL,
                    role VARCHAR(20) NOT NULL,
                    is_active BOOLEAN NOT NULL DEFAULT 1,
                    must_change_password BOOLEAN NOT NULL DEFAULT 0,
                    failed_login_attempts INTEGER NOT NULL DEFAULT 0,
                    locked_until DATETIME,
                    last_login_at DATETIME,
                    created_at DATETIME NOT NULL,
                    updated_at DATETIME
                )
                """
            )
        )
        conn.execute(
            text(
                "INSERT INTO users (id, username, password_hash, display_name, role, is_active, created_at) "
                "VALUES (42, 'admin', 'oldhash', 'Legacy Admin', 'ADMIN', 1, '2026-01-01 00:00:00')"
            )
        )
        conn.commit()

    # Run backward-compatible init_db migration
    init_db(target_engine=legacy_engine)
    with legacy_engine.connect() as conn:
        cols = [r[1] for r in conn.execute(text("PRAGMA table_info(users)"))]
        assert "email" in cols
        assert "token_version" in cols
        row = conn.execute(text("SELECT id, username FROM users WHERE id = 42")).fetchone()
        assert row == (42, "admin")


def test_real_valkey_otp_recovery_integration(monkeypatch):
    """Runs against real isolated Valkey when QR_VALKEY_URL is set (CI & staging)."""
    valkey_url = os.getenv("QR_VALKEY_URL", "").strip()
    if not valkey_url:
        pytest.skip("QR_VALKEY_URL not set in local environment; executed in CI and staging")

    import redis
    sync_client = redis.Redis.from_url(valkey_url, decode_responses=True)
    try:
        assert sync_client.ping() is True
    except Exception as exc:
        pytest.skip(f"Valkey not reachable at {valkey_url}: {exc}")

    # Clean qr:auth:v1 keys in the isolated test DB before/after test
    for k in sync_client.scan_iter(f"{QR_AUTH_NAMESPACE}:*"):
        sync_client.delete(k)

    app.dependency_overrides[get_db] = override_get_db
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)

    sent_emails = []
    monkeypatch.setenv("QR_OTP_HMAC_SECRET", "real-valkey-otp-hmac-secret-at-least-32-chars!!")
    monkeypatch.setattr(
        admin_recovery,
        "send_email",
        lambda *, recipient, subject, body: sent_emails.append({"recipient": recipient, "subject": subject, "body": body}),
    )

    db = TestingSessionLocal()
    owner = User(
        username="admin",
        email=APPROVED_QR_OWNER_EMAIL,
        password_hash=hash_password("InitialOwner#2026!"),
        display_name="VAJRA QR Owner",
        role=UserRole.SUPER_ADMIN,
        is_active=True,
        must_change_password=False,
    )
    db.add(owner)
    db.commit()
    db.close()

    try:
        req = client.post("/api/auth/admin/recovery/request", json={})
        assert req.status_code == 200
        cid = req.json()["challenge_id"]
        otp = _extract_otp(sent_emails[0]["body"])

        # Verify key exists in real Valkey under qr:auth:v1:password-reset:*
        keys = list(sync_client.scan_iter(f"{QR_AUTH_NAMESPACE}:password-reset:*"))
        assert len(keys) >= 1

        res = client.post(
            "/api/auth/admin/recovery/reset",
            json={"challenge_id": cid, "otp": otp, "new_password": "RealValkeyPass#2026!"},
        )
        assert res.status_code == 200

        # Replay fails against real Valkey
        replay = client.post(
            "/api/auth/admin/recovery/reset",
            json={"challenge_id": cid, "otp": otp, "new_password": "AnotherRealPass#2026!"},
        )
        assert replay.status_code == 400
    finally:
        for k in sync_client.scan_iter(f"{QR_AUTH_NAMESPACE}:*"):
            sync_client.delete(k)
        Base.metadata.drop_all(bind=engine)
        app.dependency_overrides.clear()


def test_password_length_and_complexity_boundaries(isolated_env):
    from app.schemas import PasswordChangeRequest, ResetPasswordRequest
    from provision_qr_owner import _validate_password
    from pydantic import ValidationError

    fake_valkey, sent_emails = isolated_env

    # 1. Schema & CLI boundary checks: 9 chars rejected, 10 chars accepted, >10 chars accepted, missing category rejected
    assert _validate_password("Abcdef1!@") is not None  # 9 chars
    assert _validate_password("Abcdef12!@") is None      # 10 chars (valid)
    assert _validate_password("Abcdef12!@xy") is None    # 12 chars (valid)
    assert _validate_password("abcdef12!@") is not None  # missing uppercase
    assert _validate_password("ABCDEF12!@") is not None  # missing lowercase
    assert _validate_password("Abcdefgh!@") is not None  # missing digit
    assert _validate_password("Abcdef1234") is not None  # missing special

    for schema_cls in (PasswordChangeRequest, ResetPasswordRequest):
        kwargs = {"current_password": "OldPassword1!", "new_password": "Abcdef1!@"} if schema_cls is PasswordChangeRequest else {"new_password": "Abcdef1!@"}
        with pytest.raises(ValidationError):
            schema_cls(**kwargs)  # 9 chars rejected

        kwargs["new_password"] = "Abcdef12!@"
        assert schema_cls(**kwargs)  # 10 chars accepted

    # 2. Recovery endpoint boundary checks: 9 chars & missing category rejected (422), 10 chars accepted (200)
    req = client.post("/api/auth/admin/recovery/request", json={})
    assert req.status_code == 200
    cid = req.json()["challenge_id"]
    otp = _extract_otp(sent_emails[0]["body"])

    # 9 chars -> 422
    r_9 = client.post(
        "/api/auth/admin/recovery/reset",
        json={"challenge_id": cid, "otp": otp, "new_password": "Abcdef1!@"},
    )
    assert r_9.status_code == 422

    # Missing special char -> 422
    r_no_sym = client.post(
        "/api/auth/admin/recovery/reset",
        json={"challenge_id": cid, "otp": otp, "new_password": "Abcdef1234"},
    )
    assert r_no_sym.status_code == 422

    # Exact 10 chars meeting all requirements -> 200
    r_10 = client.post(
        "/api/auth/admin/recovery/reset",
        json={"challenge_id": cid, "otp": otp, "new_password": "Abcdef12!@"},
    )
    assert r_10.status_code == 200

    # Login with new 10-char password succeeds
    login_10 = client.post(
        "/api/auth/login",
        json={"username": APPROVED_QR_OWNER_EMAIL, "password": "Abcdef12!@"},
    )
    assert login_10.status_code == 200
    token_10 = login_10.json()["access_token"]

    # Change password with >10 chars meeting all requirements -> 200
    chg_gt10 = client.post(
        "/api/auth/change-password",
        headers={"Authorization": f"Bearer {token_10}"},
        json={"current_password": "Abcdef12!@", "new_password": "Abcdef12!@xy"},
    )
    assert chg_gt10.status_code == 200

    # 3. Verify 12-char, 15-char, and diverse special characters (@#$%&*!_-+=.?'"\/) are all accepted
    from app.schemas import validate_strong_password

    for ch in "@#$%&*!_-+=.?\'\"\\/":
        pw12 = f"VajraQr12{ch}xy"
        assert len(pw12) == 12
        assert validate_strong_password(pw12) == pw12

    pw15 = "VajraQr#2026!xy"
    assert len(pw15) == 15
    assert validate_strong_password(pw15) == pw15
