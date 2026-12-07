import importlib
import io
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parent.parent


class MainSiteSecurityTest(unittest.TestCase):
    """The main site without a real Postgres: the database module is replaced by a stub."""

    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory()
        os.environ.setdefault("SECRET_KEY", "test-secret")
        os.environ.setdefault("MASTER_PASSWORD", "test-master")
        os.environ["FLEX_DB_PATH"] = os.path.join(cls.temp_dir.name, "flex.db")
        cls.saved_database = sys.modules.get("database")
        sys.modules["database"] = MagicMock()
        for name in ("app", "mizan_app", "kids_world", "flex_dryclean.app"):
            sys.modules.pop(name, None)
        cls.m = importlib.import_module("app")
        cls.mizan = importlib.import_module("mizan_app")

    @classmethod
    def tearDownClass(cls):
        for name in ("app", "mizan_app", "kids_world"):
            sys.modules.pop(name, None)
        if cls.saved_database is not None:
            sys.modules["database"] = cls.saved_database
        else:
            sys.modules.pop("database", None)
        cls.temp_dir.cleanup()

    def test_private_database_never_served_even_with_tricky_paths(self):
        private = ROOT / "static" / "uploads" / ".flex_private"
        private.mkdir(parents=True, exist_ok=True)
        (private / "flex.db").write_text("SECRET")
        try:
            client = self.m.app.test_client()
            for path in ("/static/uploads/.flex_private/flex.db", "/static/uploads/%2E/.flex_private/flex.db",
                         "/static/uploads/./.flex_private/flex.db", "/static/x/../uploads/.flex_private/flex.db",
                         "/static/uploads//.flex_private/flex.db"):
                response = client.get(path)
                self.assertEqual(response.status_code, 404, path)
                self.assertNotIn(b"SECRET", response.data)
        finally:
            (private / "flex.db").unlink()
            private.rmdir()

    def test_superadmin_limit_ignores_forged_forwarded_for_and_has_a_global_cap(self):
        with self.m.app.test_request_context(headers={"X-Forwarded-For": "6.6.6.6"}):
            self.assertNotEqual(self.m.request_ip_address(), "6.6.6.6")
        self.m._admin_login_attempts.clear()
        for i in range(self.m.ADMIN_LOGIN_GLOBAL_MAX):
            self.m.record_admin_login_failure(f"10.0.{i // 250}.{i % 250}")
        self.assertTrue(self.m.admin_login_is_blocked("203.0.113.9"))
        self.m._admin_login_attempts.clear()

    def test_mizan_passwords_are_salted_and_old_ones_still_work(self):
        new_hash = self.mizan._hash_password("Correct Horse 9")
        self.assertTrue(new_hash.startswith(("scrypt:", "pbkdf2:")))
        self.assertTrue(self.mizan._password_matches(new_hash, "Correct Horse 9"))
        self.assertFalse(self.mizan._password_matches(new_hash, "wrong"))
        old_hash = self.mizan._legacy_hash("Correct Horse 9")
        self.assertTrue(self.mizan._password_matches(old_hash, "Correct Horse 9"))

    def test_mizan_login_is_throttled(self):
        admins = [{"username": "editor", "passwordHash": self.mizan._hash_password("Right Pass 1"), "role": "admin", "source": "stored"}]
        self.mizan._mizan_login_failures.clear()
        with patch.object(self.mizan, "_all_admins", return_value=admins), \
                self.m.app.test_request_context(environ_base={"REMOTE_ADDR": "198.51.100.7"}):
            for _ in range(self.mizan.MIZAN_LOGIN_MAX_PER_IP):
                self.assertIsNone(self.mizan._find_admin("editor", "guess"))
            # blocked now, even with the right password
            self.assertIsNone(self.mizan._find_admin("editor", "Right Pass 1"))
        self.mizan._mizan_login_failures.clear()

    def test_mizan_page_escapes_news_fields(self):
        source = (ROOT / "static" / "mizan" / "app.js").read_text(encoding="utf-8")
        for unsafe in ("<h2>${item.title}</h2>", "<h3>${item.title}</h3>", "<p>${item.summary}</p>",
                       'src="${item.image || fallbackImage}"', "<strong>${item.title}</strong>"):
            self.assertNotIn(unsafe, source)
        self.assertIn("function safeImageUrl", source)


class FlexSecurityTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        os.environ["FLEX_DB_PATH"] = os.path.join(self.temp_dir.name, "flex.db")
        sys.modules.pop("flex_dryclean.app", None)
        self.m = importlib.import_module("flex_dryclean.app")
        self.m.app.config["TESTING"] = True
        self.c = self.m.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def register(self, client, phone="599000001"):
        client.post("/register", data={"business_name": "مغسلة", "full_name": "مالك", "phone_prefix": "00970", "phone": phone,
                                       "password": "StrongPass123", "password_confirm": "StrongPass123", "currency": "ILS"})
        with self.m.db() as k:
            k.execute("UPDATE businesses SET subscription_status='active',subscription_end='2099-01-01T00:00'")

    def login(self, client, password="StrongPass123", phone="599000001", prefix="00970"):
        return client.post("/login", data={"phone_prefix": prefix, "phone": phone, "password": password})

    def test_own_session_key(self):
        os.environ["SECRET_KEY"] = "main-site-key"
        try:
            self.assertNotEqual(self.m.flex_secret_key(), "main-site-key")
        finally:
            os.environ.pop("SECRET_KEY", None)

    def test_old_sessions_end_when_password_changes(self):
        self.register(self.c)
        phone = self.m.app.test_client()
        self.login(phone)
        self.assertEqual(phone.get("/").status_code, 200)
        self.c.post("/settings/password", data={"current_password": "StrongPass123", "new_password": "NewStrongPass456",
                                                "new_password_confirm": "NewStrongPass456"})
        self.assertEqual(self.c.get("/").status_code, 200)  # the device that changed it stays in
        self.assertEqual(phone.get("/").status_code, 302)   # the other one is signed out
        self.assertEqual(self.login(phone, "NewStrongPass456").status_code, 302)
        self.assertEqual(phone.get("/").status_code, 200)

    def test_lock_cannot_be_dodged_by_changing_the_number_format(self):
        self.register(self.c)
        guest = self.m.app.test_client()
        formats = [("00970", "599000001"), ("00972", "+970599000001"), ("00962", "+970599000001"),
                   ("00965", "+970599000001"), ("00963", "+970599000001")]
        for attempt in range(12):
            prefix, phone = formats[attempt % len(formats)]
            self.login(guest, "wrong-password", phone, prefix)
        self.login(guest, "StrongPass123")
        self.assertEqual(guest.get("/").status_code, 302)

    def test_forms_from_other_sites_are_refused(self):
        self.register(self.c)
        bad = self.c.post("/settings/business", data={"business_name": "مخترق", "currency": "ILS"},
                          headers={"Origin": "https://mizan.rtstudio.store"})
        self.assertEqual(bad.status_code, 403)
        good = self.c.post("/settings/business", data={"business_name": "مغسلة", "currency": "ILS"},
                           headers={"Origin": "http://localhost"})
        self.assertEqual(good.status_code, 302)
        self.assertEqual(self.c.get("/login").headers.get("X-Frame-Options"), "DENY")

    def test_signups_per_address_are_limited(self):
        for n in range(self.m.SIGNUPS_PER_IP_PER_DAY + 1):
            client = self.m.app.test_client()
            client.post("/register", data={"business_name": "م", "full_name": "م", "phone_prefix": "00970", "phone": f"59900010{n}",
                                           "password": "StrongPass123", "password_confirm": "StrongPass123", "currency": "ILS"})
        with self.m.db() as k:
            self.assertEqual(k.execute("SELECT COUNT(*) FROM businesses").fetchone()[0], self.m.SIGNUPS_PER_IP_PER_DAY)

    def test_excel_text_never_becomes_a_formula(self):
        self.assertEqual(self.m.safe_cells(["=HYPERLINK(\"x\")", "+1", "عادي", 5]), ["'=HYPERLINK(\"x\")", "'+1", "عادي", 5])

    def test_laundry_with_a_logo_can_be_deleted(self):
        from PIL import Image
        self.register(self.c)
        picture = io.BytesIO()
        Image.new("RGB", (50, 50), "red").save(picture, "PNG")
        picture.seek(0)
        self.c.post("/settings/logo", data={"logo": (picture, "l.png")}, content_type="multipart/form-data")
        with self.m.db() as k:
            self.assertEqual(self.m.delete_business_account(k, 1), 1)
            self.assertEqual(k.execute("SELECT COUNT(*) FROM business_logos").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
