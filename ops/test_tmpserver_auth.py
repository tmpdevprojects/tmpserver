import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

_TEMP_DB = tempfile.TemporaryDirectory(prefix="tmpserver-auth-test-")
os.environ["TMP_AUTH_DB"] = os.path.join(_TEMP_DB.name, "auth.sqlite3")

from ops import tmpserver_auth as auth  # noqa: E402
from ops import tmpserver_redaction  # noqa: E402


class SharedAuthTests(unittest.TestCase):
    def setUp(self):
        with auth._db() as db:
            db.execute("DELETE FROM sessions")
            db.execute("DELETE FROM challenges")
            db.execute("DELETE FROM invitations")
            db.execute("DELETE FROM ip_limits")
            db.execute("DELETE FROM users")

    def bootstrap(self):
        return auth.bootstrap_owner("owner@example.com", "owner@example.com", "a-long-test-password-123")

    def test_legacy_schema_migrates_optional_mfa_off_and_allows_password_login(self):
        original_db_path = auth.DB_PATH
        password = "legacy-owner-password-123"
        with tempfile.TemporaryDirectory(prefix="tmpserver-legacy-auth-") as temp_dir:
            auth.DB_PATH = Path(temp_dir) / "auth.sqlite3"
            try:
                salt, digest = auth._password_record(password)
                with sqlite3.connect(auth.DB_PATH) as db:
                    db.execute("""
                        CREATE TABLE users (
                            id TEXT PRIMARY KEY,
                            email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                            role TEXT NOT NULL,
                            password_salt TEXT NOT NULL,
                            password_hash TEXT NOT NULL,
                            failed_attempts INTEGER NOT NULL DEFAULT 0,
                            lockout_until INTEGER NOT NULL DEFAULT 0,
                            disabled INTEGER NOT NULL DEFAULT 0,
                            created_at INTEGER NOT NULL
                        )
                    """)
                    db.execute(
                        "INSERT INTO users(id,email,role,password_salt,password_hash,created_at) VALUES(?,?,?,?,?,?)",
                        ("legacy-owner", "owner@example.com", "owner", salt, digest, auth._now()),
                    )

                with auth._db() as db:
                    columns = {row["name"] for row in db.execute("PRAGMA table_info(users)")}
                    owner = db.execute("SELECT * FROM users WHERE id='legacy-owner'").fetchone()
                self.assertIn("mfa_email", columns)
                self.assertIn("invited_by", columns)
                self.assertFalse(bool(owner["mfa_email"]))
                result = auth.authenticate_password("owner@example.com", password, "198.51.100.23")
                self.assertTrue(result["ok"])
                self.assertFalse(result["mfaRequired"])
                self.assertEqual(auth.session_user(result["token"])["id"], "legacy-owner")
            finally:
                auth.DB_PATH = original_db_path

    def test_owner_bootstrap_is_one_time_and_password_hash_is_not_plaintext(self):
        owner = self.bootstrap()
        self.assertEqual(owner["role"], "owner")
        self.assertIsNone(auth.bootstrap_owner("owner@example.com", "owner@example.com", "another-long-password"))
        with auth._db() as db:
            row = db.execute("SELECT password_hash,password_salt FROM users WHERE id=?", (owner["id"],)).fetchone()
        self.assertNotEqual(row["password_hash"], "a-long-test-password-123")
        self.assertTrue(row["password_salt"])

    def test_third_bad_password_starts_one_hour_account_lockout(self):
        self.bootstrap()
        for attempt in range(2):
            result = auth.authenticate_password("owner@example.com", "wrong", f"192.0.2.{attempt + 1}")
            self.assertFalse(result["ok"])
        result = auth.authenticate_password("owner@example.com", "wrong", "192.0.2.3")
        self.assertFalse(result["ok"])
        success = auth.authenticate_password("owner@example.com", "a-long-test-password-123", "192.0.2.4")
        self.assertFalse(success["ok"])
        with auth._db() as db:
            row = db.execute("SELECT failed_attempts,lockout_until FROM users WHERE email='owner@example.com'").fetchone()
        self.assertEqual(row["failed_attempts"], 3)
        self.assertGreaterEqual(row["lockout_until"], auth._now() + auth.LOCKOUT_SECONDS - 1)

    def test_password_session_is_revocable_and_opaque(self):
        owner = self.bootstrap()
        result = auth.authenticate_password("owner@example.com", "a-long-test-password-123", "198.51.100.2")
        self.assertTrue(result["ok"])
        self.assertEqual(auth.session_user(result["token"])["id"], owner["id"])
        with auth._db() as db:
            stored = db.execute("SELECT token_hash FROM sessions").fetchone()["token_hash"]
        self.assertNotEqual(stored, result["token"])
        auth.revoke_session(result["token"])
        self.assertIsNone(auth.session_user(result["token"]))

    def test_email_second_factor_issues_no_session_until_code_passes(self):
        owner = self.bootstrap()
        with auth._db() as db:
            db.execute("UPDATE users SET mfa_email=1 WHERE id=?", (owner["id"],))
        result = auth.authenticate_password("owner@example.com", "a-long-test-password-123", "198.51.100.3")
        self.assertTrue(result["mfaRequired"])
        self.assertNotIn("token", result)
        verified = auth.verify_login_challenge(result["challengeId"], result["code"], "198.51.100.3")
        self.assertIsNotNone(verified)
        self.assertEqual(auth.session_user(verified["token"])["email"], "owner@example.com")

    def test_bad_email_codes_count_toward_the_same_three_attempt_lockout(self):
        owner = self.bootstrap()
        with auth._db() as db:
            db.execute("UPDATE users SET mfa_email=1 WHERE id=?", (owner["id"],))
        login = auth.authenticate_password("owner@example.com", "a-long-test-password-123", "198.51.100.4")
        for attempt in range(3):
            self.assertIsNone(auth.verify_login_challenge(login["challengeId"], "000000" if login["code"] != "000000" else "000001", f"198.51.100.{attempt + 4}"))
        self.assertFalse(auth.authenticate_password("owner@example.com", "a-long-test-password-123", "198.51.100.8")["ok"])
        with auth._db() as db:
            row = db.execute("SELECT lockout_until FROM users WHERE id=?", (owner["id"],)).fetchone()
        self.assertGreater(row["lockout_until"], auth._now())

    def test_malformed_verification_codes_count_as_failed_attempts(self):
        owner = self.bootstrap()
        challenge_id, code = auth.create_challenge("owner@example.com", "login", auth.LOGIN_CHALLENGE_TTL_SECONDS)
        self.assertIsNone(auth._verify_challenge(challenge_id, "12x456", "login", "198.51.100.9"))
        with auth._db() as db:
            row = db.execute("SELECT attempts FROM challenges").fetchone()
            user = db.execute("SELECT failed_attempts FROM users WHERE id=?", (owner["id"],)).fetchone()
        self.assertEqual(row["attempts"], 1)
        self.assertEqual(user["failed_attempts"], 1)

    def test_password_lockout_expires_after_one_hour(self):
        owner = self.bootstrap()
        with auth._db() as db:
            db.execute("UPDATE users SET failed_attempts=3,lockout_until=? WHERE id=?", (auth._now() - 1, owner["id"]))
        result = auth.authenticate_password("owner@example.com", "a-long-test-password-123", "192.0.2.15")
        self.assertTrue(result["ok"])
        with auth._db() as db:
            row = db.execute("SELECT failed_attempts,lockout_until FROM users WHERE id=?", (owner["id"],)).fetchone()
        self.assertEqual(row["failed_attempts"], 0)
        self.assertEqual(row["lockout_until"], 0)

    def test_collaborators_are_limited_to_minecraft_routes(self):
        allows = auth.collaborator_role_allows
        viewer_reads = (
            "/api/minecraft/overview", "/api/minecraft/settings", "/api/minecraft/logs",
        )
        for path in viewer_reads:
            self.assertTrue(allows("viewer", "GET", path), path)
        non_minecraft_reads = (
            "/api/state", "/api/settings", "/api/websites", "/api/cloud/files",
            "/api/cloud/download", "/api/cloud/preview", "/api/gmail/status",
            "/api/gmail/proxy/labels", "/api/gmail/proxy/messages",
            "/api/gmail/proxy/messages/msg_abc123", "/api/logs",
            "/api/auth/users", "/api/auth/invitations",
        )
        for path in non_minecraft_reads + ("/api/minecraft/plugins", "/api/minecraft/players", "/api/minecraft/update-status"):
            self.assertFalse(allows("viewer", "GET", path), path)
        for path in viewer_reads + ("/api/minecraft/plugins", "/api/minecraft/players", "/api/minecraft/update-status"):
            self.assertTrue(allows("admin", "GET", path), path)
        for path in non_minecraft_reads:
            self.assertFalse(allows("admin", "GET", path), path)
        viewer_writes = (
            "/api/minecraft/settings", "/api/minecraft/plugins/delete", "/api/minecraft/whitelist",
            "/api/minecraft/lifecycle", "/api/cloud/delete", "/api/cloud/upload-chunk", "/api/websites",
            "/api/gmail/proxy/messages/send",
        )
        for path in viewer_writes:
            self.assertFalse(allows("viewer", "POST", path), path)
        admin_minecraft_writes = (
            "/api/minecraft/settings", "/api/minecraft/plugins/upload", "/api/minecraft/plugins/delete",
            "/api/minecraft/whitelist", "/api/minecraft/command", "/api/minecraft/lifecycle",
            "/api/minecraft/backup", "/api/minecraft/players",
        )
        for path in admin_minecraft_writes:
            self.assertTrue(allows("admin", "POST", path), path)
        admin_non_minecraft_writes = (
            "/api/cloud/delete", "/api/cloud/upload-chunk", "/api/cloud/folder",
            "/api/websites", "/api/websites/demo/delete", "/api/websites/demo/deploy",
            "/api/gmail/proxy/messages/send", "/api/gmail/proxy/messages/msg_abc123/modify",
        )
        for path in admin_non_minecraft_writes:
            self.assertFalse(allows("admin", "POST", path), path)
        for path in ("/api/auth/invitations", "/api/auth/users/role", "/api/auth/mfa/disable", "/api/gmail/access-token", "/api/gmail/disconnect"):
            self.assertFalse(allows("admin", "POST", path), path)
        self.assertFalse(allows("viewer", "GET", "/api/minecraft/command"))
        self.assertFalse(allows("viewer", "DELETE", "/api/minecraft/settings"))

    def test_recovery_revokes_sessions_and_invitation_role_is_scoped(self):
        owner = self.bootstrap()
        session = auth.authenticate_password("owner@example.com", "a-long-test-password-123", "203.0.113.1")["token"]
        challenge_id, code = auth.create_challenge("owner@example.com", "recovery", 600)
        self.assertTrue(auth.complete_recovery(challenge_id, code, "a-new-test-password-456"))
        self.assertIsNone(auth.session_user(session))
        self.assertTrue(auth.authenticate_password("owner@example.com", "a-new-test-password-456", "203.0.113.2")["ok"])
        invite, invite_token = auth.create_invitation("viewer@example.com", "viewer", owner["id"])
        accepted = auth.accept_invitation(invite_token, "viewer-test-password-789")
        self.assertEqual(accepted["user"]["role"], "viewer")
        self.assertEqual(auth.session_user(accepted["token"])["role"], "viewer")
        self.assertIsNone(auth.accept_invitation(invite_token, "viewer-test-password-789"))
        viewer_challenge_id, viewer_code = auth.create_challenge("viewer@example.com", "recovery", 600)
        self.assertTrue(auth.complete_recovery(viewer_challenge_id, viewer_code, "viewer-reset-password-456"))
        self.assertIsNone(auth.session_user(accepted["token"]))
        viewer_login = auth.authenticate_password("viewer@example.com", "viewer-reset-password-456", "203.0.113.9")
        self.assertTrue(viewer_login["ok"])
        self.assertEqual(viewer_login["user"]["role"], "viewer")
        self.assertTrue(auth.change_user_role(accepted["user"]["id"], "admin"))
        self.assertTrue(auth.remove_user(accepted["user"]["id"]))
        self.assertIsNone(auth.session_user(accepted["token"]))
        self.assertFalse(auth.remove_user(owner["id"]))


    def test_viewer_minecraft_settings_redact_whitelist_and_operator_names(self):
        settings = {"viewDistance": 8, "whitelistedPlayers": ["BroodyFoil99867"], "ops": ["PrivilegedUser"]}
        redacted = tmpserver_redaction.redact_minecraft_settings(settings)
        self.assertEqual(redacted["whitelistedPlayers"], [])
        self.assertEqual(redacted["ops"], [])
        self.assertTrue(redacted["playerNamesRedacted"])
        self.assertEqual(settings["whitelistedPlayers"], ["BroodyFoil99867"])
        self.assertEqual(settings["ops"], ["PrivilegedUser"])

    def test_viewer_minecraft_logs_redact_known_and_contextual_player_names(self):
        lines = [
            "[Server thread/INFO]: BroodyFoil99867 joined the game",
            "[Not Secure] <UnknownGuest> hello everyone",
            "[Server thread/INFO]: OtherGuest issued server command: /spawn",
            "[Server thread/INFO]: UUID of player PastGuest is 00000000-0000-0000-0000-000000000000",
            "[Server thread/INFO]: Done (2.0s)! For help, type \"help\"",
        ]
        redacted = tmpserver_redaction.redact_minecraft_logs(lines, ["BroodyFoil99867", "PrivilegedUser"])
        joined = "\n".join(redacted)
        for username in ("BroodyFoil99867", "UnknownGuest", "OtherGuest", "PastGuest"):
            self.assertNotIn(username, joined)
        self.assertIn("[player] joined the game", joined)
        self.assertIn("<[player]> hello everyone", joined)
        self.assertIn("Done (2.0s)", joined)


if __name__ == "__main__":
    unittest.main()
