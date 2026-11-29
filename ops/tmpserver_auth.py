"""Host-side shared TMP authentication and Minecraft-scoped access control.

No secrets are logged. The database stores password/code/session hashes only.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


DB_PATH = Path(os.environ.get("TMP_AUTH_DB", "/var/lib/tmpserver-auth/auth.sqlite3")).expanduser()
SESSION_TTL_SECONDS = 12 * 60 * 60
LOGIN_CHALLENGE_TTL_SECONDS = 5 * 60
RECOVERY_CHALLENGE_TTL_SECONDS = 10 * 60
INVITATION_TTL_SECONDS = 7 * 24 * 60 * 60
MAX_LOGIN_ATTEMPTS = 3
LOCKOUT_SECONDS = 60 * 60
MAX_CHALLENGE_ATTEMPTS = 3
PASSWORD_MIN_LENGTH = 12
PASSWORD_MAX_LENGTH = 256
COLLABORATOR_READ_PATHS = {
    "/api/state",
    "/api/settings",
    "/api/websites",
    "/api/cloud/files",
    "/api/cloud/download",
    "/api/cloud/preview",
    "/api/gmail/status",
    "/api/minecraft/overview",
    "/api/minecraft/settings",
    "/api/minecraft/logs",
}
ADMIN_ONLY_READ_PATHS = {"/api/logs", "/api/minecraft/plugins", "/api/minecraft/players"}
ADMIN_WRITE_PATHS = {
    "/api/websites",
    "/api/cloud/upload",
    "/api/cloud/upload-chunk",
    "/api/cloud/upload-complete",
    "/api/cloud/upload-cancel",
    "/api/cloud/delete",
    "/api/cloud/folder",
    "/api/minecraft/plugins/upload",
    "/api/minecraft/plugins/delete",
    "/api/minecraft/whitelist",
    "/api/minecraft/command",
    "/api/minecraft/lifecycle",
    "/api/minecraft/backup",
    "/api/minecraft/settings",
    "/api/minecraft/players",
    "/api/gmail/proxy/messages/send",
}


def collaborator_role_allows(role: str, method: str, path: str) -> bool:
    if role not in {"admin", "viewer"}:
        return False
    if method == "GET":
        if path in COLLABORATOR_READ_PATHS:
            return True
        if path.startswith("/api/gmail/proxy/"):
            suffix = path.removeprefix("/api/gmail/proxy")
            return suffix == "/labels" or suffix == "/messages" or bool(
                re.fullmatch(r"/messages/(?!send(?:/|$))[A-Za-z0-9_-]{1,256}(?:/attachments/[A-Za-z0-9_-]{1,256})?", suffix)
            )
        return role == "admin" and path in ADMIN_ONLY_READ_PATHS
    if method != "POST" or role != "admin":
        return False
    if path in ADMIN_WRITE_PATHS:
        return True
    return bool(
        re.fullmatch(r"/api/websites/[a-z0-9-]+/(?:deploy|lifecycle|delete)", path)
        or re.fullmatch(r"/api/gmail/proxy/messages/[A-Za-z0-9_-]{1,256}/modify", path)
    )


def _now() -> int:
    return int(time.time())


def _normal_email(value: str) -> str:
    return value.strip().casefold()


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def validate_password(password: Any) -> str:
    if not isinstance(password, str) or not PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH:
        raise ValueError(f"Use a password between {PASSWORD_MIN_LENGTH} and {PASSWORD_MAX_LENGTH} characters.")
    if any(ord(char) < 32 or ord(char) == 127 for char in password):
        raise ValueError("Passwords cannot contain control characters.")
    return password


def _password_record(password: str, salt: bytes | None = None) -> tuple[str, str]:
    salt = salt or secrets.token_bytes(16)
    derived = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return _b64(salt), _b64(derived)


def _password_matches(password: str, salt_text: str, hash_text: str) -> bool:
    try:
        salt = _unb64(salt_text)
        actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
        return hmac.compare_digest(actual, _unb64(hash_text))
    except (ValueError, TypeError):
        return False


def _code_hash(code: str, salt: bytes) -> str:
    return _b64(hashlib.pbkdf2_hmac("sha256", code.encode("ascii"), salt, 200_000, dklen=32))


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _ensure_storage() -> None:
    parent = DB_PATH.parent
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        os.chmod(parent, 0o700)
    except OSError:
        pass


@contextmanager
def _db() -> Iterator[sqlite3.Connection]:
    _ensure_storage()
    connection = sqlite3.connect(str(DB_PATH), timeout=10, isolation_level=None)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA busy_timeout=10000")
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=FULL")
        _schema(connection)
        yield connection
    finally:
        connection.close()
        for suffix in ("", "-wal", "-shm"):
            try:
                os.chmod(str(DB_PATH) + suffix, 0o600)
            except OSError:
                pass


def _schema(db: sqlite3.Connection) -> None:
    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            email TEXT NOT NULL UNIQUE COLLATE NOCASE,
            role TEXT NOT NULL CHECK (role IN ('owner','admin','viewer')),
            password_salt TEXT NOT NULL,
            password_hash TEXT NOT NULL,
            failed_attempts INTEGER NOT NULL DEFAULT 0,
            lockout_until INTEGER NOT NULL DEFAULT 0,
            mfa_email INTEGER NOT NULL DEFAULT 0,
            disabled INTEGER NOT NULL DEFAULT 0,
            created_at INTEGER NOT NULL,
            invited_by TEXT
        );
        CREATE TABLE IF NOT EXISTS sessions (
            token_hash TEXT PRIMARY KEY,
            user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_at INTEGER NOT NULL,
            expires_at INTEGER NOT NULL,
            revoked INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS sessions_user ON sessions(user_id, revoked);
        CREATE TABLE IF NOT EXISTS challenges (
            id_hash TEXT PRIMARY KEY,
            email TEXT NOT NULL COLLATE NOCASE,
            purpose TEXT NOT NULL CHECK (purpose IN ('login','recovery','mfa_enable')),
            code_salt TEXT NOT NULL,
            code_hash TEXT NOT NULL,
            expires_at INTEGER NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            created_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS challenges_email ON challenges(email, purpose);
        CREATE TABLE IF NOT EXISTS invitations (
            id TEXT PRIMARY KEY,
            token_hash TEXT NOT NULL UNIQUE,
            email TEXT NOT NULL COLLATE NOCASE,
            role TEXT NOT NULL CHECK (role IN ('admin','viewer')),
            invited_by TEXT NOT NULL,
            created_at INTEGER NOT NULL,
            expires_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS ip_limits (
            ip_hash TEXT PRIMARY KEY,
            failures INTEGER NOT NULL DEFAULT 0,
            window_started INTEGER NOT NULL,
            blocked_until INTEGER NOT NULL DEFAULT 0
        );
    """)


def _public_user(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    return {"id": row["id"], "email": row["email"], "role": row["role"], "mfaEmail": bool(row["mfa_email"])}


def status(owner_email: str) -> dict[str, Any]:
    normalized = _normal_email(owner_email) if owner_email else ""
    with _db() as db:
        row = db.execute("SELECT id FROM users WHERE role='owner' AND email=? AND disabled=0", (normalized,)).fetchone()
    return {"initialized": row is not None, "ownerConfigured": bool(normalized)}


def bootstrap_owner(owner_email: str, verified_email: str, password: str) -> dict[str, Any] | None:
    normalized_owner = _normal_email(owner_email)
    if not normalized_owner or _normal_email(verified_email) != normalized_owner:
        return None
    password = validate_password(password)
    salt, digest = _password_record(password)
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute("SELECT id FROM users WHERE role='owner' LIMIT 1").fetchone()
        if existing:
            db.rollback()
            return None
        user_id = str(uuid.uuid4())
        db.execute("INSERT INTO users(id,email,role,password_salt,password_hash,created_at) VALUES(?,?,?,?,?,?)",
                   (user_id, normalized_owner, "owner", salt, digest, _now()))
        row = db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        db.commit()
    return _public_user(row)


def _ip_key(ip_address: str) -> str:
    # Hash remote addresses in storage; the auth database never keeps raw IP strings.
    return hashlib.sha256((os.environ.get("TMP_AUTH_IP_SALT", "tmpserver-local-ip-limit") + ip_address).encode()).hexdigest()


def ip_blocked(ip_address: str) -> bool:
    key = _ip_key(ip_address)
    now = _now()
    with _db() as db:
        row = db.execute("SELECT blocked_until,window_started FROM ip_limits WHERE ip_hash=?", (key,)).fetchone()
        return bool(row and (row["blocked_until"] > now or now - row["window_started"] < 3600 and row["failures"] >= 10))


def _record_ip_failure(db: sqlite3.Connection, ip_address: str) -> None:
    key = _ip_key(ip_address)
    now = _now()
    row = db.execute("SELECT failures,window_started FROM ip_limits WHERE ip_hash=?", (key,)).fetchone()
    if not row or now - row["window_started"] >= 3600:
        db.execute("INSERT INTO ip_limits(ip_hash,failures,window_started,blocked_until) VALUES(?,?,?,0) ON CONFLICT(ip_hash) DO UPDATE SET failures=excluded.failures,window_started=excluded.window_started,blocked_until=0", (key, 1, now))
    else:
        failures = int(row["failures"]) + 1
        db.execute("UPDATE ip_limits SET failures=?,blocked_until=? WHERE ip_hash=?", (failures, now + LOCKOUT_SECONDS if failures >= 10 else 0, key))


def _record_account_failure(email: str, ip_address: str | None = None) -> bool:
    normalized = _normal_email(email)
    now = _now()
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT failed_attempts,lockout_until FROM users WHERE email=? AND disabled=0", (normalized,)).fetchone()
        if row:
            if row["lockout_until"] > now:
                db.rollback()
                return True
            count = 0 if row["lockout_until"] and row["lockout_until"] <= now else int(row["failed_attempts"])
            count += 1
            lockout = now + LOCKOUT_SECONDS if count >= MAX_LOGIN_ATTEMPTS else 0
            db.execute("UPDATE users SET failed_attempts=?,lockout_until=? WHERE email=?", (count, lockout, normalized))
        if ip_address:
            _record_ip_failure(db, ip_address)
        db.commit()
    return bool(row and lockout)


def _account_blocked(db: sqlite3.Connection, email: str, now: int) -> bool:
    row = db.execute("SELECT lockout_until FROM users WHERE email=? AND disabled=0", (_normal_email(email),)).fetchone()
    return bool(row and row["lockout_until"] > now)


def _create_session(db: sqlite3.Connection, user_id: str) -> str:
    raw = secrets.token_urlsafe(48)
    now = _now()
    db.execute("INSERT INTO sessions(token_hash,user_id,created_at,expires_at) VALUES(?,?,?,?)",
               (_token_hash(raw), user_id, now, now + SESSION_TTL_SECONDS))
    return raw


def authenticate_password(email: str, password: str, ip_address: str) -> dict[str, Any]:
    normalized = _normal_email(email)
    if ip_blocked(ip_address):
        return {"ok": False, "reason": "invalid"}
    with _db() as db:
        row = db.execute("SELECT * FROM users WHERE email=? AND disabled=0", (normalized,)).fetchone()
    if not row:
        _record_account_failure(normalized, ip_address)
        return {"ok": False, "reason": "invalid"}
    now = _now()
    if row["lockout_until"] > now:
        return {"ok": False, "reason": "invalid"}
    if row["lockout_until"] and row["lockout_until"] <= now:
        with _db() as db:
            db.execute("UPDATE users SET failed_attempts=0,lockout_until=0 WHERE id=?", (row["id"],))
    if not isinstance(password, str) or not _password_matches(password, row["password_salt"], row["password_hash"]):
        locked = _record_account_failure(normalized, ip_address)
        return {"ok": False, "reason": "locked" if locked else "invalid"}
    if row["mfa_email"]:
        challenge_id, code = create_challenge(normalized, "login", LOGIN_CHALLENGE_TTL_SECONDS)
        return {"ok": True, "mfaRequired": True, "challengeId": challenge_id, "code": code, "user": _public_user(row)}
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        current = db.execute("SELECT * FROM users WHERE id=? AND disabled=0", (row["id"],)).fetchone()
        if not current or current["lockout_until"] > _now():
            db.rollback()
            return {"ok": False, "reason": "invalid"}
        db.execute("UPDATE users SET failed_attempts=0,lockout_until=0 WHERE id=?", (row["id"],))
        token = _create_session(db, row["id"])
        public = _public_user(current)
        db.commit()
    return {"ok": True, "mfaRequired": False, "token": token, "user": public}


def create_challenge(email: str, purpose: str, ttl: int) -> tuple[str, str]:
    if purpose not in {"login", "recovery", "mfa_enable"}:
        raise ValueError("Unsupported verification purpose.")
    challenge_id = secrets.token_urlsafe(32)
    code = f"{secrets.randbelow(1_000_000):06d}"
    salt = secrets.token_bytes(16)
    now = _now()
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM challenges WHERE email=? AND purpose=?", (_normal_email(email), purpose))
        db.execute("INSERT INTO challenges(id_hash,email,purpose,code_salt,code_hash,expires_at,created_at) VALUES(?,?,?,?,?,?,?)",
                   (_token_hash(challenge_id), _normal_email(email), purpose, _b64(salt), _code_hash(code, salt), now + ttl, now))
        db.commit()
    return challenge_id, code


def _verify_challenge(challenge_id: str, code: str, purpose: str, ip_address: str | None = None) -> tuple[str, str] | None:
    if not isinstance(challenge_id, str) or not 20 <= len(challenge_id) <= 128:
        return None
    key = _token_hash(challenge_id)
    now = _now()
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM challenges WHERE id_hash=? AND purpose=?", (key, purpose)).fetchone()
        if not row:
            db.rollback()
            return None
        email = row["email"]
        if row["expires_at"] <= now:
            db.execute("DELETE FROM challenges WHERE id_hash=?", (key,))
            db.commit()
            return None
        if _account_blocked(db, email, now):
            db.rollback()
            return None
        valid_format = isinstance(code, str) and len(code) == 6 and code.isascii() and code.isdigit()
        expected = _code_hash(code, _unb64(row["code_salt"])) if valid_format else ""
        if not valid_format or not hmac.compare_digest(expected, row["code_hash"]):
            tries = int(row["attempts"]) + 1
            db.execute("UPDATE challenges SET attempts=? WHERE id_hash=?", (tries, key))
            db.commit()
            locked = _record_account_failure(email, ip_address)
            if tries >= MAX_CHALLENGE_ATTEMPTS or locked:
                with _db() as cleanup:
                    cleanup.execute("DELETE FROM challenges WHERE id_hash=?", (key,))
            return None
        db.execute("DELETE FROM challenges WHERE id_hash=?", (key,))
        db.commit()
    return email, key


def verify_login_challenge(challenge_id: str, code: str, ip_address: str) -> dict[str, Any] | None:
    result = _verify_challenge(challenge_id, code, "login", ip_address)
    if not result:
        return None
    email, _ = result
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM users WHERE email=? AND disabled=0", (email,)).fetchone()
        if not row or row["lockout_until"] > _now() or not row["mfa_email"]:
            db.rollback()
            return None
        db.execute("UPDATE users SET failed_attempts=0,lockout_until=0 WHERE id=?", (row["id"],))
        token = _create_session(db, row["id"])
        public = _public_user(row)
        db.commit()
    return {"token": token, "user": public}


def session_user(token: str | None) -> dict[str, Any] | None:
    if not token or len(token) < 40 or len(token) > 256:
        return None
    now = _now()
    with _db() as db:
        row = db.execute("SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=? AND s.expires_at>? AND s.revoked=0 AND u.disabled=0", (_token_hash(token), now)).fetchone()
    return _public_user(row) if row else None


def create_session_for_user(user_id: str) -> str | None:
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT id FROM users WHERE id=? AND disabled=0", (user_id,)).fetchone()
        if not row:
            db.rollback()
            return None
        token = _create_session(db, user_id)
        db.commit()
    return token


def revoke_session(token: str | None) -> None:
    if not token:
        return
    with _db() as db:
        db.execute("UPDATE sessions SET revoked=1 WHERE token_hash=?", (_token_hash(token),))


def _update_password(email: str, password: str) -> bool:
    password = validate_password(password)
    salt, digest = _password_record(password)
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT id FROM users WHERE email=? AND disabled=0", (_normal_email(email),)).fetchone()
        if not row:
            db.rollback()
            return False
        db.execute("UPDATE users SET password_salt=?,password_hash=?,failed_attempts=0,lockout_until=0 WHERE id=?", (salt, digest, row["id"]))
        db.execute("UPDATE sessions SET revoked=1 WHERE user_id=?", (row["id"],))
        db.commit()
    return True


def recover_owner(owner_email: str, verified_email: str, password: str) -> bool:
    normalized = _normal_email(owner_email)
    if not normalized or _normal_email(verified_email) != normalized:
        return False
    return _update_password(normalized, password)


def start_recovery(email: str) -> tuple[str, str, bool]:
    normalized = _normal_email(email)
    with _db() as db:
        row = db.execute("SELECT id FROM users WHERE email=? AND disabled=0", (normalized,)).fetchone()
    challenge_id, code = create_challenge(normalized, "recovery", RECOVERY_CHALLENGE_TTL_SECONDS)
    return challenge_id, code, row is not None


def complete_recovery(challenge_id: str, code: str, password: str) -> bool:
    password = validate_password(password)
    result = _verify_challenge(challenge_id, code, "recovery")
    if not result:
        return False
    return _update_password(result[0], password)


def start_mfa_enable(user_id: str) -> tuple[str, str] | None:
    with _db() as db:
        row = db.execute("SELECT email,mfa_email FROM users WHERE id=? AND disabled=0", (user_id,)).fetchone()
    if not row or row["mfa_email"]:
        return None
    return create_challenge(row["email"], "mfa_enable", LOGIN_CHALLENGE_TTL_SECONDS)


def verify_mfa_enable(user_id: str, challenge_id: str, code: str, ip_address: str) -> bool:
    with _db() as db:
        row = db.execute("SELECT email FROM users WHERE id=? AND disabled=0", (user_id,)).fetchone()
    if not row:
        return False
    result = _verify_challenge(challenge_id, code, "mfa_enable", ip_address)
    if not result or result[0] != row["email"]:
        return False
    with _db() as db:
        db.execute("UPDATE users SET mfa_email=1 WHERE id=? AND disabled=0", (user_id,))
    return True


def disable_mfa(user_id: str, password: str) -> bool:
    with _db() as db:
        row = db.execute("SELECT email,password_salt,password_hash FROM users WHERE id=? AND disabled=0", (user_id,)).fetchone()
    if not row or not _password_matches(password, row["password_salt"], row["password_hash"]):
        if row:
            _record_account_failure(row["email"])
        return False
    with _db() as db:
        db.execute("UPDATE users SET mfa_email=0,failed_attempts=0,lockout_until=0 WHERE id=?", (user_id,))
    return True


def verify_user_password(user_id: str, password: str) -> bool:
    with _db() as db:
        row = db.execute("SELECT email,password_salt,password_hash,lockout_until FROM users WHERE id=? AND disabled=0", (user_id,)).fetchone()
    if not row or row["lockout_until"] > _now():
        return False
    if not isinstance(password, str) or not _password_matches(password, row["password_salt"], row["password_hash"]):
        _record_account_failure(row["email"])
        return False
    return True


def create_invitation(email: str, role: str, invited_by: str) -> tuple[dict[str, Any], str]:
    normalized = _normal_email(email)
    if not normalized or len(normalized) > 254 or "@" not in normalized:
        raise ValueError("Enter a valid collaborator email address.")
    if role not in {"admin", "viewer"}:
        raise ValueError("Choose Viewer or Admin.")
    invitation_id = str(uuid.uuid4())
    token = secrets.token_urlsafe(40)
    now = _now()
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM users WHERE email=? AND disabled=0", (normalized,)).fetchone():
            db.rollback()
            raise ValueError("An account already exists for that email.")
        if db.execute("SELECT 1 FROM invitations WHERE email=?", (normalized,)).fetchone():
            db.rollback()
            raise ValueError("An invitation is already pending for that email.")
        db.execute("INSERT INTO invitations(id,token_hash,email,role,invited_by,created_at,expires_at) VALUES(?,?,?,?,?,?,?)",
                   (invitation_id, _token_hash(token), normalized, role, invited_by, now, now + INVITATION_TTL_SECONDS))
        db.commit()
    return ({"id": invitation_id, "email": normalized, "role": role, "createdAt": now, "expiresAt": now + INVITATION_TTL_SECONDS}, token)


def delete_invitation(invitation_id: str) -> bool:
    with _db() as db:
        cursor = db.execute("DELETE FROM invitations WHERE id=?", (invitation_id,))
    return cursor.rowcount > 0


def list_invitations() -> list[dict[str, Any]]:
    now = _now()
    with _db() as db:
        db.execute("DELETE FROM invitations WHERE expires_at<=?", (now,))
        rows = db.execute("SELECT id,email,role,created_at,expires_at FROM invitations ORDER BY created_at DESC").fetchall()
    return [{"id": row["id"], "email": row["email"], "role": row["role"], "createdAt": row["created_at"], "expiresAt": row["expires_at"]} for row in rows]


def accept_invitation(token: str, password: str) -> dict[str, Any] | None:
    password = validate_password(password)
    if not isinstance(token, str) or len(token) < 32 or len(token) > 256:
        return None
    salt, digest = _password_record(password)
    now = _now()
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        invite = db.execute("SELECT * FROM invitations WHERE token_hash=? AND expires_at>?", (_token_hash(token), now)).fetchone()
        if not invite or invite["role"] not in {"viewer", "admin"}:
            db.rollback()
            return None
        if db.execute("SELECT 1 FROM users WHERE email=?", (invite["email"],)).fetchone():
            db.execute("DELETE FROM invitations WHERE id=?", (invite["id"],))
            db.commit()
            return None
        user_id = str(uuid.uuid4())
        db.execute("INSERT INTO users(id,email,role,password_salt,password_hash,created_at,invited_by) VALUES(?,?,?,?,?,?,?)",
                   (user_id, invite["email"], invite["role"], salt, digest, now, invite["invited_by"]))
        db.execute("DELETE FROM invitations WHERE id=?", (invite["id"],))
        row = db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        session_token = _create_session(db, user_id)
        db.commit()
    return {"user": _public_user(row), "token": session_token}


def list_users() -> list[dict[str, Any]]:
    with _db() as db:
        rows = db.execute("SELECT id,email,role,mfa_email,created_at FROM users ORDER BY CASE role WHEN 'owner' THEN 0 WHEN 'admin' THEN 1 ELSE 2 END,email").fetchall()
    return [{"id": row["id"], "email": row["email"], "role": row["role"], "mfaEmail": bool(row["mfa_email"]), "createdAt": row["created_at"]} for row in rows]


def change_user_role(user_id: str, role: str) -> bool:
    if role not in {"admin", "viewer"}:
        raise ValueError("Choose Viewer or Admin.")
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT role FROM users WHERE id=? AND disabled=0", (user_id,)).fetchone()
        if not row or row["role"] == "owner":
            db.rollback()
            return False
        db.execute("UPDATE users SET role=? WHERE id=?", (role, user_id))
        db.commit()
    return True


def remove_user(user_id: str) -> bool:
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT role FROM users WHERE id=?", (user_id,)).fetchone()
        if not row or row["role"] == "owner":
            db.rollback()
            return False
        db.execute("UPDATE users SET disabled=1 WHERE id=?", (user_id,))
        db.execute("UPDATE sessions SET revoked=1 WHERE user_id=?", (user_id,))
        db.commit()
    return True
