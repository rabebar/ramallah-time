import importlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from glob import glob
from unittest import mock

from flask import Flask

POSTGRES = (sorted(glob("/usr/lib/postgresql/*/bin")) or [None])[-1]


@unittest.skipUnless(POSTGRES, "needs a local Postgres")
class ContactsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.as_user = []
        if os.getuid() == 0:
            shutil.chown(cls.dir, "postgres")
            cls.as_user = ["runuser", "-u", "postgres", "--"]
        run = lambda *a: subprocess.run([*cls.as_user, *a], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd="/")
        run(f"{POSTGRES}/initdb", "-D", f"{cls.dir}/d", "-A", "trust", "-U", "postgres")
        run(f"{POSTGRES}/pg_ctl", "-D", f"{cls.dir}/d", "-o", f"-k {cls.dir} -p 5545 -c listen_addresses=''", "-l", f"{cls.dir}/log", "-w", "start")
        cls.saved = {n: sys.modules.pop(n, None) for n in ("database", "contacts")}
        with mock.patch.dict(os.environ, {"DATABASE_URL": f"postgresql://postgres@/postgres?host={cls.dir}&port=5545"}):
            cls.database = importlib.import_module("database")
        cls.c = importlib.import_module("contacts")
        cls.app = Flask(__name__)
        cls.app.secret_key = "k"
        cls.app.register_blueprint(cls.c.contacts_bp)
        cls.app.add_url_rule("/superadmin", "super_admin", lambda: "")
        cls.app.add_url_rule("/superadmin/login", "super_admin_login", lambda: "")

    @classmethod
    def tearDownClass(cls):
        subprocess.run([*cls.as_user, f"{POSTGRES}/pg_ctl", "-D", f"{cls.dir}/d", "-m", "immediate", "stop"], stdout=subprocess.DEVNULL, cwd="/")
        shutil.rmtree(cls.dir, ignore_errors=True)
        for name, module in cls.saved.items():
            sys.modules.pop(name, None)
            if module is not None:
                sys.modules[name] = module

    def setUp(self):
        self.c.waiting_count()
        c = self.database.get_db_connection()
        c.cursor().execute("DELETE FROM contact_requests")
        c.commit()
        c.close()
        self.c._sent.clear()

    def send(self, name="سامي", phone="0599123456", page="flex", email="", message="كم السعر؟", **headers):
        return self.app.test_client().post("/contact", json={"name": name, "phone": phone, "page": page, "email": email, "message": message}, headers={"X-RT-Contact": "1", **headers}).status_code

    def test_phone(self):
        for typed, clean in (("0599 123 456", "970599123456"), ("٠٥٦٩١٢٣٤٥٦", "970569123456"), ("0521234567", "972521234567"), ("+962 79 123 4567", "962791234567"),
                             ("00970599123456", "970599123456"), ("12345", ""), ("hello", ""), (None, "")):
            self.assertEqual(self.c.clean_phone(typed), clean)

    def test_saved_once_and_answered(self):
        self.assertEqual([self.send(email="s@x.ps"), self.send()], [200, 200])  # the same message twice is kept once
        self.assertEqual(self.c.waiting_count(), 1)
        with self.app.test_request_context():
            self.assertEqual(self.c.superadmin_context(), {})
        client = self.app.test_client()
        rid = self.c._rows("SELECT * FROM contact_requests")[0]["id"]
        client.post(f"/superadmin/contacts/{rid}", data={"action": "done"})
        self.assertEqual(self.c.waiting_count(), 1)  # not the admin
        with client.session_transaction() as s:
            s["is_superadmin"] = True
        client.post(f"/superadmin/contacts/{rid}", data={"action": "done"})
        self.assertEqual(self.c.waiting_count(), 0)
        client.post(f"/superadmin/contacts/{rid}", data={"action": "delete"})
        self.assertEqual(self.c._rows("SELECT * FROM contact_requests"), [])

    def test_refused(self):
        self.assertEqual([self.send(name=""), self.send(phone="123"), self.send(email="x@"), self.send(message=" ")], [400] * 4)
        self.assertEqual(self.send(**{"X-RT-Contact": "0"}), 403)
        self.assertEqual(self.send(**{"Sec-Fetch-Site": "cross-site"}), 403)
        self.assertEqual([self.send(phone=f"059912345{i}") for i in range(6)], [200] * 5 + [429])
        self.assertEqual(self.send(phone="0599000000", **{"CF-Connecting-IP": "9.9.9.9"}), 200)


if __name__ == "__main__":
    unittest.main()
