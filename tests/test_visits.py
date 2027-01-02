import importlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from glob import glob
from unittest import mock

from flask import Flask

POSTGRES = (sorted(glob("/usr/lib/postgresql/*/bin")) or [None])[-1]
PHONE = "Mozilla/5.0 (iPhone) Safari/604"


@unittest.skipUnless(POSTGRES, "needs a local Postgres")
class VisitsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.as_user = []
        if os.getuid() == 0:
            shutil.chown(cls.dir, "postgres")
            cls.as_user = ["runuser", "-u", "postgres", "--"]
        run = lambda *a: subprocess.run([*cls.as_user, *a], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd="/")
        run(f"{POSTGRES}/initdb", "-D", f"{cls.dir}/d", "-A", "trust", "-U", "postgres")
        run(f"{POSTGRES}/pg_ctl", "-D", f"{cls.dir}/d", "-o", f"-k {cls.dir} -p 5544 -c listen_addresses=''", "-l", f"{cls.dir}/log", "-w", "start")
        cls.saved = {n: sys.modules.pop(n, None) for n in ("database", "visits")}
        with mock.patch.dict(os.environ, {"DATABASE_URL": f"postgresql://postgres@/postgres?host={cls.dir}&port=5544"}):
            cls.database = importlib.import_module("database")
        cls.v = importlib.import_module("visits")
        cls.app = Flask(__name__)
        cls.app.secret_key = "k"
        cls.app.register_blueprint(cls.v.visits_bp)

    @classmethod
    def tearDownClass(cls):
        subprocess.run([*cls.as_user, f"{POSTGRES}/pg_ctl", "-D", f"{cls.dir}/d", "-m", "immediate", "stop"], stdout=subprocess.DEVNULL, cwd="/")
        shutil.rmtree(cls.dir, ignore_errors=True)
        for name, module in cls.saved.items():
            sys.modules.pop(name, None)
            if module is not None:
                sys.modules[name] = module

    def setUp(self):
        self.v.summary()
        self.sql("DELETE FROM site_visitors")

    def sql(self, statement):
        c = self.database.get_db_connection()
        c.cursor().execute(statement)
        c.commit()
        c.close()

    def visit(self, page="home", ip="1.1.1.1", agent=PHONE, admin=False, **headers):
        client = self.app.test_client()
        if admin:
            with client.session_transaction() as s:
                s["is_superadmin"] = True
        r = client.post("/visit", headers={"X-RT-Visit": page, "CF-Connecting-IP": ip, "User-Agent": agent, **headers})
        self.assertEqual(r.status_code, 204)

    def pages(self):
        return {p["key"]: p["today"] for p in self.v.summary()["pages"]}

    def test_people_not_opens(self):
        for _ in range(5):
            self.visit()
        self.visit("flex")
        self.visit(ip="2.2.2.2")
        self.assertEqual(self.v.summary()["site"]["today"], 2)
        self.assertEqual(self.pages(), {"home": 2, "flex": 1, "debtflex": 0, "lajnaflex": 0, "kids": 0, "websites": 0, "links": 0})

    def test_not_people(self):
        self.visit(agent="Googlebot Mozilla/5.0")
        self.visit(agent="")
        self.visit(agent="Mozilla/5.0 HeadlessChrome")
        self.visit(admin=True)
        self.visit("nothing")
        self.visit(**{"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(self.v.summary()["site"]["today"], 0)

    def test_days_and_weeks(self):
        real = date(2026, 12, 23)
        for back, ip in ((0, "1"), (1, "1"), (6, "1"), (7, "1"), (13, "1"), (13, "2")):
            with mock.patch.object(self.v, "today", return_value=real - timedelta(days=back)):
                self.visit(ip=ip)
        with mock.patch.object(self.v, "today", return_value=real):
            self.assertEqual(self.v.summary()["site"], {"total": 6, "today": 1, "yesterday": 1, "week": 3, "prev_week": 3})
        with mock.patch.object(self.v, "today", return_value=real - timedelta(days=7)):
            self.assertIsNone(self.v.summary()["site"]["prev_week"])  # too early to compare

    def test_old_opens_are_kept_apart(self):
        self.sql("INSERT INTO join_page_visits(source) VALUES('home'),('home'),('flex')")
        s = self.v.summary()
        self.assertEqual((s["old_opens"], s["site"]["total"]), (2, 0))

    def test_stats_feed(self):
        sys.modules.pop("stats_api", None)
        with mock.patch.dict(sys.modules, {"kids_world": mock.MagicMock(github_apk_downloads=lambda: 1)}), \
                mock.patch.dict(os.environ, {"STATS_TOKEN": "x" * 30}):
            app = Flask(__name__)
            app.register_blueprint(importlib.import_module("stats_api").stats_bp)
            self.visit("flex")
            data = app.test_client().get("/stats/" + "x" * 30).json
        sys.modules.pop("stats_api", None)
        self.assertEqual(data["site_visits"], {"total": 1, "today": 1, "yesterday": 0, "week": 1, "prev_week": None})
        self.assertEqual([p["key"] for p in data["page_visits"]], ["home", "flex", "debtflex", "lajnaflex", "kids", "websites", "links"])


if __name__ == "__main__":
    unittest.main()
