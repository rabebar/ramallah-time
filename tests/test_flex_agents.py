import importlib
import io
import os
import re
import sys
import tempfile
import unittest
from unittest.mock import MagicMock


class FlexAgentsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory()
        os.environ.setdefault("SECRET_KEY", "test-secret")
        os.environ.setdefault("MASTER_PASSWORD", "test-master")
        os.environ["FLEX_DB_PATH"] = os.path.join(cls.temp_dir.name, "flex.db")
        cls.saved_database = sys.modules.get("database")
        sys.modules["database"] = MagicMock()
        for name in ("app", "mizan_app", "kids_world", "flex_agents", "flex_dryclean.app"):
            sys.modules.pop(name, None)
        cls.m = importlib.import_module("app")
        cls.flex = importlib.import_module("flex_dryclean.app")

    @classmethod
    def tearDownClass(cls):
        for name in ("app", "mizan_app", "kids_world", "flex_agents"):
            sys.modules.pop(name, None)
        if cls.saved_database is not None:
            sys.modules["database"] = cls.saved_database
        else:
            sys.modules.pop("database", None)
        cls.temp_dir.cleanup()

    def admin(self):
        client = self.m.app.test_client()
        with client.session_transaction() as s:
            s["is_superadmin"] = True
            s["superadmin_csrf"] = "tok"
            s["superadmin_session_version"] = 1
        return client

    def csrf(self, client, path):
        html = client.get(path).get_data(as_text=True)
        return re.search(r'name="_csrf_token" value="([^"]+)"', html).group(1)

    def test_full_agent_flow(self):
        # a laundry registers itself (pending)
        with self.flex.db() as c:
            bid = c.execute("INSERT INTO businesses(name,phone,subscription_status,setup_paid) VALUES('مغسلة التل','+963951000111','pending',0)").lastrowid
            c.execute("INSERT INTO users(business_id,full_name,phone,password_hash) VALUES(?,?,?,?)", (bid, 'صاحب', '+963951000111', 'x'))

        admin = self.admin()
        r = admin.post("/superadmin/agents", data={"_csrf_token": "tok", "full_name": "وكيل سوريا", "phone": "00963900000001", "country": "سوريا", "id_number": "123"})
        self.assertEqual(r.status_code, 302)
        with admin.session_transaction() as s:
            msg = s["_flashes"][-1][1]
        password = msg.rsplit(": ", 1)[1]

        # agent cannot reach portal without login; wrong password fails
        agent = self.m.app.test_client()
        self.assertIn("/agents/login", agent.get("/agents").headers["Location"])
        tok = self.csrf(agent, "/agents/login")
        agent.post("/agents/login", data={"_csrf_token": tok, "phone": "963900000001", "password": "wrong"})
        self.assertIn("/agents/login", agent.get("/agents").headers["Location"])
        agent.post("/agents/login", data={"_csrf_token": tok, "phone": "963900000001", "password": password})
        page = agent.get("/agents")
        self.assertEqual(page.status_code, 200)

        # request without receipt is refused; with receipt goes pending
        tok = self.csrf(agent, "/agents")
        agent.post("/agents/requests", data={"_csrf_token": tok, "kind": "new", "months": "6", "laundry_name": "مغسلة التل", "laundry_phone": "963951000111"})
        agent.post("/agents/requests", data={"_csrf_token": tok, "kind": "new", "months": "6", "laundry_name": "مغسلة التل", "laundry_phone": "963951000111",
                                             "receipt": (io.BytesIO(b"\x89PNGfake"), "r.png", "image/png")}, content_type="multipart/form-data")
        with self.flex.db() as c:
            reqs = c.execute("SELECT * FROM agent_requests").fetchall()
            self.assertEqual(len(reqs), 1)
            self.assertEqual(reqs[0]["status"], "pending")
            self.assertEqual(reqs[0]["amount"], 152.0)
            # nothing activated by the agent
            self.assertEqual(c.execute("SELECT subscription_status FROM businesses WHERE id=?", (bid,)).fetchone()[0], "pending")

        # agent cannot open admin endpoints
        self.assertEqual(agent.post(f"/superadmin/agent-requests/{reqs[0]['id']}", data={"action": "approve"}).status_code, 403)
        self.assertEqual(agent.get(f"/superadmin/agent-requests/{reqs[0]['id']}/receipt").status_code, 403)

        # admin sees receipt and approves
        self.assertEqual(admin.get(f"/superadmin/agent-requests/{reqs[0]['id']}/receipt").data, b"\x89PNGfake")
        admin.post(f"/superadmin/agent-requests/{reqs[0]['id']}", data={"_csrf_token": "tok", "action": "approve"})
        with self.flex.db() as c:
            b = c.execute("SELECT * FROM businesses WHERE id=?", (bid,)).fetchone()
            self.assertEqual(b["subscription_status"], "active")
            com = c.execute("SELECT commission FROM agent_commissions").fetchone()[0]
            self.assertAlmostEqual(com, 20 + 91 * 0.35)
        page = agent.get("/agents").get_data(as_text=True)
        self.assertIn("مغسلة التل", page)
        self.assertIn("51.85$", page)

        # settle
        aid = b["agent_id"]
        admin.post(f"/superadmin/agents/{aid}", data={"_csrf_token": "tok", "action": "settle"})
        with self.flex.db() as c:
            self.assertEqual(c.execute("SELECT settled FROM agent_commissions").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
