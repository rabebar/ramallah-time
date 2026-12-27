import importlib
import os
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

    def rows(self, query):
        with self.flex.db() as c:
            return [tuple(r) for r in c.execute(query)]

    def test_demo_data_comes_and_goes_without_touching_real_data(self):
        from datetime import datetime
        from flex_dryclean.demo_data import fill_demo
        with self.flex.db() as c:
            bid, _ = self.flex.create_business_account(c, "مغسلة عرض", "مالك", "+965500000077", "KWD", "x")
            real = c.execute("INSERT INTO customers(business_id,name,phone,display_phone) VALUES(?,'زبون حقيقي','r1','+965511')", (bid,)).lastrowid
            oid = c.execute("INSERT INTO orders(business_id,customer_id,order_no,total,paid) VALUES(?,?,'REAL-1',9,9)", (bid, real)).lastrowid
            c.execute("INSERT INTO order_items(order_id,service_name,quantity,unit,unit_price,line_total) VALUES(?,'قميص',1,'قطعة',9,9)", (oid,))
            c.execute("INSERT INTO payments(business_id,order_id,amount) VALUES(?,?,9)", (bid, oid))
            c.execute("INSERT INTO expenses(business_id,expense_date,category,amount,note) VALUES(?,'2026-01-01','أخرى',1,'حقيقي')", (bid,))
        tables = ("customers", "orders", "order_items", "payments", "order_deliveries", "expenses", "services", "businesses")

        def snapshot():
            with self.flex.db() as c:
                return {t: [tuple(r) for r in c.execute(f"SELECT * FROM {t} ORDER BY id")] for t in tables}
        before = snapshot()
        url = f"/superadmin/flex/accounts/{bid}/subscription"
        self.assertEqual(self.m.app.test_client().post(url, data={"action": "demo_fill"}).status_code, 403)
        admin = self.admin()
        for _ in range(2):  # pressing twice refreshes, never doubles
            admin.post(url, data={"_csrf_token": "tok", "action": "demo_fill"})
            with self.flex.db() as c:
                self.assertEqual(c.execute("SELECT COUNT(*) FROM customers WHERE business_id=?", (bid,)).fetchone()[0], 9)
                self.assertEqual(c.execute("SELECT COUNT(*) FROM orders WHERE business_id=?", (bid,)).fetchone()[0], 11)
        admin.post(url, data={"_csrf_token": "tok", "action": "demo_clear"})
        self.assertEqual(snapshot(), before)
        for hour, minute in ((0, 10), (9, 0), (16, 20), (23, 50)):
            now = datetime(2026, 12, 19, hour, minute)
            with self.flex.db() as c:
                fill_demo(c, bid, "Asia/Kuwait", 3, now)
                today = c.execute("SELECT COUNT(*) FROM orders WHERE business_id=? AND date(due_date)='2026-12-19'", (bid,)).fetchone()[0]
                self.assertEqual(today, 6)
                self.assertEqual(c.execute("SELECT COUNT(*) FROM orders WHERE business_id=? AND id!=? AND (total<=0 OR paid>total OR created_at>?)", (bid, oid, str(now))).fetchone()[0], 0)
                self.assertEqual(c.execute("SELECT COUNT(*) FROM payments WHERE business_id=? AND order_id!=? AND paid_at>?", (bid, oid, str(now))).fetchone()[0], 0)
        admin.post(url, data={"_csrf_token": "tok", "action": "demo_clear"})

    def stub_panel(self):
        from unittest import mock
        import sys
        database = sys.modules["database"]
        stubs = [mock.patch.object(database, "get_app_setting", lambda key, default=None: "1" if "version" in key.lower() else (default or "")),
                 mock.patch.object(self.m, "get_payment_settings", lambda: {}),
                 mock.patch.object(self.m.kids_world, "get_db_connection", mock.Mock(side_effect=RuntimeError)),
                 mock.patch.object(self.m.kids_world, "github_apk_downloads", lambda: {})]
        for stub in stubs:
            stub.start()
            self.addCleanup(stub.stop)

    def test_activity_counts_only_real_work(self):
        from flex_dryclean.demo_data import fill_demo
        with self.flex.db() as c:
            bid, _ = self.flex.create_business_account(c, "مغسلة النشاط", "مالك", "+970500000088", "ILS", "x")
        self.stub_panel()
        admin = self.admin()
        self.assertIn("لم يبدأ بعد", admin.get("/superadmin").get_data(as_text=True))
        with self.flex.db() as c:
            fill_demo(c, bid, "Asia/Hebron", 2)
            cid = c.execute("INSERT INTO customers(business_id,name,phone,display_phone,created_at) VALUES(?,'زبون حقيقي','r9','+970599',local_now())", (bid,)).lastrowid
            c.execute("INSERT INTO orders(business_id,customer_id,order_no,created_at) VALUES(?,?,'R-1','2026-12-21 10:00:00')", (bid, cid))
        page = admin.get("/superadmin").get_data(as_text=True)
        self.assertIn('<td class="num"><div class="l1 ">1</div><div class="l2"><span class="fx-demo">وهمي</span></div>', page)
        self.assertIn('<td class="num c-cust"><div class="l1 ">1</div>', page)
        self.assertIn('<div class="l1">21/12/2026</div>', page)

    def test_one_free_trial_month(self):
        with self.flex.db() as c:
            bid = c.execute("INSERT INTO businesses(name,phone,subscription_status,setup_paid) VALUES('مغسلة تجربة','+963951000222','pending',0)").lastrowid
        url = f"/superadmin/flex/accounts/{bid}/subscription"
        self.assertEqual(self.m.app.test_client().post(url, data={"action": "trial"}).status_code, 403)
        admin = self.admin()

        def account():
            with self.flex.db() as c:
                return dict(c.execute("SELECT * FROM businesses WHERE id=?", (bid,)).fetchone())
        admin.post(url, data={"_csrf_token": "tok", "action": "trial"})
        first = account()
        days = (__import__("datetime").datetime.fromisoformat(first["subscription_end"]) - __import__("datetime").datetime.now()).total_seconds() / 86400
        self.assertAlmostEqual(days, 30, delta=0.1)
        self.assertEqual((first["subscription_status"], first["setup_paid"]), ("active", 0))
        with self.flex.db() as c:
            c.execute("UPDATE businesses SET subscription_status='expired',subscription_end='2020-01-01T00:00' WHERE id=?", (bid,))
        admin.post(url, data={"_csrf_token": "tok", "action": "trial"})
        self.assertEqual(account()["subscription_status"], "expired")
        admin.post(url, data={"_csrf_token": "tok", "action": "activate", "months": "3"})
        self.assertEqual((account()["subscription_status"], account()["setup_paid"]), ("active", 1))

    def test_two_week_trial(self):
        from datetime import datetime
        admin = self.admin()

        def days_left(business_id):
            with self.flex.db() as c:
                row = c.execute("SELECT * FROM businesses WHERE id=?", (business_id,)).fetchone()
            self.assertEqual((row["subscription_status"], row["setup_paid"]), ("active", 0))
            return (datetime.fromisoformat(row["subscription_end"]) - datetime.now()).total_seconds() / 86400
        with self.flex.db() as c:
            bid = c.execute("INSERT INTO businesses(name,phone,subscription_status,setup_paid) VALUES('أسبوعين','+963951000333','pending',0)").lastrowid
        url = f"/superadmin/flex/accounts/{bid}/subscription"
        admin.post(url, data={"_csrf_token": "tok", "action": "trial", "days": "14"})
        self.assertAlmostEqual(days_left(bid), 14, delta=0.1)
        admin.post(url, data={"_csrf_token": "tok", "action": "trial", "days": "30"})  # one trial only
        self.assertAlmostEqual(days_left(bid), 14, delta=0.1)
        admin.post("/superadmin/flex/accounts", data={"_csrf_token": "tok", "business_name": "مغسلة", "full_name": "أبو علي", "phone_prefix": "970",
                                                      "phone": "0599777777", "currency": "ILS", "start": "trial14"})
        with admin.session_transaction() as s:
            self.assertIn("معك أسبوعين تجربة مجانية", s["flex_new_account"]["text"])
        with self.flex.db() as c:
            new = c.execute("SELECT business_id FROM users WHERE phone='+970599777777'").fetchone()[0]
        self.assertAlmostEqual(days_left(new), 14, delta=0.1)

    def test_subscription_accounts(self):
        from datetime import date, timedelta
        self.stub_panel()
        admin = self.admin()
        with self.flex.db() as c:
            bid, uid = self.flex.create_business_account(c, "مغسلة محمود", "محمود", "+962500000999", "JOD", "x")
            c.execute("DELETE FROM flex_payments")
            c.execute("DELETE FROM agent_commissions")
        send = lambda path, **data: admin.post(path, data={"_csrf_token": "tok", **data})
        account = f"/superadmin/flex/accounts/{bid}/subscription"
        pay = "/superadmin/flex/payments"

        def rows():
            with self.flex.db() as c:
                return [(r["kind"], r["months"], r["amount"], r["business_name"]) for r in c.execute("SELECT * FROM flex_payments ORDER BY id")]

        def end():
            with self.flex.db() as c:
                return c.execute("SELECT subscription_end FROM businesses WHERE id=?", (bid,)).fetchone()[0]
        self.assertEqual(self.m.app.test_client().post(pay, data={"what": "setup"}).status_code, 403)
        send(account, action="trial", days="14")
        before = end()
        send(pay, business_id=bid, what="setup")
        send(pay, business_id=bid, what="setup")  # once only
        self.assertEqual(rows(), [("setup", None, 61.0, "مغسلة محمود")])
        self.assertEqual(end(), before)
        page = admin.get("/superadmin").get_data(as_text=True)
        self.assertIn("تجربة مجانية · قبضت 61$", page)
        self.assertIn("بينتهي بعد 14 يوم", page)
        # the trial ends and he pays for three months
        send(account, action="activate", months="3", paid="both")  # setup is not counted twice
        self.assertEqual(rows()[1:], [("sub", 3, 46.0, "مغسلة محمود")])
        send(account, action="activate", months="12", paid="none")
        self.assertEqual(len(rows()), 2)
        for bad in ({"what": "x"}, {"what": "3", "amount": "-5"}, {"what": "3", "amount": "nan"}, {"what": "3", "amount": "inf"}, {"what": "3", "business_id": "99999"},
                    {"what": "3", "paid_on": (date.today() + timedelta(days=5)).isoformat()}, {"what": "3", "paid_on": "x"}):
            send(pay, **{"business_id": bid, **bad})
        self.assertEqual(len(rows()), 2)
        send(pay, business_id=bid, what="6", amount="80", paid_on="2026-01-15", method="تحويل بنكي", note="خصم")
        page = admin.get("/superadmin").get_data(as_text=True)
        self.assertIn("<b>187$</b>", page)  # 61 + 46 + 80
        self.assertIn("01/2026", page)
        with self.flex.db() as c:
            last = c.execute("SELECT MAX(id) FROM flex_payments").fetchone()[0]
        self.assertEqual(self.m.app.test_client().post(f"{pay}/{last}/delete").status_code, 403)
        send(f"{pay}/{last}/delete")
        self.assertEqual(len(rows()), 2)
        send(account, action="delete")  # the money stays in the accounts
        self.assertEqual(sum(r[2] for r in rows()), 107)
        self.assertIn("مغسلة محمود", admin.get("/superadmin").get_data(as_text=True))

    def test_new_laundry_pays_setup_and_plan_together(self):
        admin = self.admin()
        with self.flex.db() as c:
            bid, _ = self.flex.create_business_account(c, "مغسلة كاملة", "مالك", "+970500000998", "ILS", "x")
        admin.post(f"/superadmin/flex/accounts/{bid}/subscription", data={"_csrf_token": "tok", "action": "activate", "months": "6", "paid": "both"})
        with self.flex.db() as c:
            self.assertEqual([(r[0], r[1]) for r in c.execute("SELECT kind,amount FROM flex_payments WHERE business_id=? ORDER BY id", (bid,))], [("sub", 280), ("setup", 200)])
            self.assertEqual({r[0] for r in c.execute("SELECT currency FROM flex_payments WHERE business_id=?", (bid,))}, {"ILS"})

    def test_laundry_pays_by_transfer_and_admin_confirms(self):
        import io
        from PIL import Image
        self.stub_panel()
        admin, flex = self.admin(), self.flex
        send = lambda path, **data: admin.post(path, data={"_csrf_token": "tok", **data})
        with flex.db() as c:
            for table in ("flex_payments", "agent_commissions", "flex_claims", "rt_payment_details"):
                c.execute(f"DELETE FROM {table}")

        def laundry(name, phone, currency):
            with flex.db() as c:
                bid, uid = flex.create_business_account(c, name, "مالك", phone, currency, "x")
            client = flex.app.test_client()
            with client.session_transaction() as s:
                s.update(user_id=uid, business_id=bid, pw=flex.password_fingerprint("x"))
            return bid, client
        bid, shop = laundry("مغسلة البيرة", "+970500000555", "ILS")
        look = lambda path="/subscription", client=shop: client.get(path).get_data(as_text=True)
        claims = lambda: self.rows("SELECT business_id,months,setup,amount,currency,status FROM flex_claims ORDER BY id")
        self.assertIn("280 شيقل", look())
        self.assertIn("200 شيقل", look())  # the setup fee, once
        # until the account details are filled in, the payment is arranged on WhatsApp and nothing can be claimed
        self.assertIn("إتمام الدفع عبر واتساب", look("/subscription/pay?months=6"))
        shop.post("/subscription/claim", data={"months": "6"})
        self.assertEqual(claims(), [])

        good = "PS92PALS000000000400123456702"
        details = "/superadmin/flex/payment-details"
        self.assertEqual(self.m.app.test_client().post(details, data={"holder": "x", "phone": "0590000000"}).status_code, 403)
        send(details, holder="ربيع", iban=good[:-1] + "3")  # one wrong digit
        send(details, holder="ربيع")
        send(details, phone="0590000000")
        self.assertEqual(self.rows("SELECT * FROM rt_payment_details"), [])
        picture = io.BytesIO()
        Image.new("L", (1500, 1500), 255).save(picture, "PNG")
        send(details, holder="ربيع البرغوثي", phone="059-0000000", iban="ps92 pals 0000 0000 0400 1234 5670 2", qr=(io.BytesIO(picture.getvalue()), "qr.png"))
        send(details, holder="ربيع البرغوثي", phone="0590000000", iban=good, qr=(io.BytesIO(b"not a picture"), "qr.png"))
        self.assertEqual(self.rows("SELECT holder,phone,iban FROM rt_payment_details"), [("ربيع البرغوثي", "0590000000", good)])

        page = look("/subscription/pay?months=6")
        for part in ("480 شيقل", "ربيع البرغوثي", f'data-copy="{good}"', f'data-copy="FLEX {bid}"', "/subscription/qr.png"):
            self.assertIn(part, page)
        self.assertEqual(shop.get("/subscription/qr.png").mimetype, "image/png")
        self.assertEqual(self.m.app.test_client().get("/superadmin/flex/payment-qr.png").status_code, 403)
        self.assertEqual(flex.app.test_client().get("/subscription/qr.png").status_code, 302)
        for _ in range(2):  # tapped twice
            shop.post("/subscription/claim", data={"months": "6", "amount": "1"})
        self.assertEqual(claims(), [(bid, 6, 1, 480.0, "ILS", "waiting")])
        self.assertIn("بانتظار تأكيد وصول المبلغ", look())
        self.assertEqual(shop.get("/").status_code, 302)  # saying it was paid opens nothing
        self.assertEqual(self.rows("SELECT * FROM flex_payments"), [])

        claim = self.rows("SELECT id FROM flex_claims")[0][0]
        url = f"/superadmin/flex/claims/{claim}"
        self.assertEqual(self.m.app.test_client().post(f"{url}/confirm").status_code, 403)
        self.assertIn("وصل المبلغ، فعّل", admin.get("/superadmin").get_data(as_text=True))
        send(f"{url}/reject")
        self.assertIn("ما وصل", admin.get("/superadmin").get_data(as_text=True))
        self.assertIn("لم يصلنا التحويل السابق", look())
        send(f"{url}/confirm")  # already decided
        self.assertEqual(self.rows("SELECT * FROM flex_payments"), [])

        shop.post("/subscription/claim", data={"months": "12"})
        url = f"/superadmin/flex/claims/{claim + 1}"
        for _ in range(2):
            send(f"{url}/confirm")
        self.assertEqual(self.rows("SELECT kind,months,amount,currency FROM flex_payments ORDER BY id"), [("sub", 12, 500.0, "ILS"), ("setup", None, 200.0, "ILS")])
        self.assertEqual(shop.get("/").status_code, 200)
        self.assertNotIn("sub-notice", look("/"))
        self.assertNotIn("رسوم التأسيس", look())  # owed once
        page = admin.get("/superadmin").get_data(as_text=True)
        self.assertIn("<b>700 ₪</b>", page)

        # three days before the end a strip appears, for the owner only
        with flex.db() as c:
            from datetime import datetime, timedelta
            c.execute("UPDATE businesses SET subscription_end=? WHERE id=?", ((datetime.now() + timedelta(days=3)).isoformat(timespec="minutes"), bid))
        self.assertIn("ينتهي اشتراكك بعد 3 أيام", look("/"))
        shop.post("/subscription/claim", data={"months": "3"})
        self.assertIn("دفعتك بانتظار التأكيد", look("/"))
        shop.post("/subscription/claim/cancel")
        self.assertIn("150 شيقل", look())

        # other countries: dollars, and no Palestinian bank details
        for number, (phone, currency) in enumerate((("+962790000555", "JOD"), ("+963950000555", "ILS"))):
            other, abroad = laundry(f"مغسلة {number}", phone, currency)
            self.assertIn("91$", look(client=abroad))
            page = look("/subscription/pay?months=6", abroad)
            self.assertIn("152$", page)
            self.assertNotIn(good, page)
            abroad.post("/subscription/claim", data={"months": "6"})
        self.assertEqual(len(claims()), 3)
        send("/superadmin/flex/payments", business_id=other, what="setup")
        self.assertIn("<b>700 ₪ + 61$</b>", admin.get("/superadmin").get_data(as_text=True))  # never one number

    def test_paid_by_mistake_becomes_a_two_week_trial(self):
        from datetime import datetime
        self.stub_panel()
        admin = self.admin()
        with self.flex.db() as c:
            bid = c.execute("INSERT INTO businesses(name,phone,subscription_status,setup_paid) VALUES('محوّلة','+963951000444','pending',0)").lastrowid
        url = f"/superadmin/flex/accounts/{bid}/subscription"
        post = lambda **data: admin.post(url, data={"_csrf_token": "tok", **data})

        def account():
            with self.flex.db() as c:
                row = dict(c.execute("SELECT * FROM businesses WHERE id=?", (bid,)).fetchone())
            row["days"] = row["subscription_end"] and round((datetime.fromisoformat(row["subscription_end"]) - datetime.now()).total_seconds() / 86400)
            return row
        post(action="to_trial")  # never activated: nothing to convert
        self.assertEqual(account()["subscription_status"], "pending")
        post(action="activate", months="3")
        self.assertEqual((account()["days"], account()["setup_paid"]), (90, 1))
        offered = lambda: admin.get("/superadmin").get_data(as_text=True).count('value="to_trial"')
        before = offered()
        post(action="to_trial")
        self.assertEqual((account()["days"], account()["setup_paid"], account()["subscription_status"]), (14, 0, "active"))
        self.assertEqual(offered(), before)
        post(action="activate", months="3")  # later he pays: the days left are kept
        self.assertEqual((account()["days"], account()["setup_paid"]), (104, 1))
        post(action="to_trial")  # a month's trial, then three months by mistake: still fixable
        self.assertEqual((account()["days"], account()["setup_paid"]), (14, 0))
        with self.flex.db() as c:
            c.execute("UPDATE businesses SET subscription_status='suspended' WHERE id=?", (bid,))
        self.assertEqual(offered(), before - 1)
        post(action="to_trial")
        self.assertEqual(account()["subscription_status"], "suspended")

    def test_admin_creates_a_laundry_account(self):
        url = "/superadmin/flex/accounts"
        data = {"_csrf_token": "tok", "business_name": "مغسلة الياسمين", "full_name": "أبو أحمد", "phone_prefix": "962",
                "phone": "0791234567", "currency": "JOD", "start": "trial"}
        self.assertEqual(self.m.app.test_client().post(url, data=data).status_code, 403)
        admin = self.admin()
        self.assertEqual(admin.post(url, data={**data, "_csrf_token": "bad"}).status_code, 403)
        admin.post(url, data={**data, "phone": "12"})
        admin.post(url, data=data)
        with admin.session_transaction() as s:
            created = dict(s["flex_new_account"])
        admin.post(url, data={**data, "business_name": "مكرر"})  # same phone
        with self.flex.db() as c:
            rows = c.execute("SELECT b.* FROM businesses b JOIN users u ON u.business_id=b.id WHERE u.phone='+962791234567'").fetchall()
            self.assertEqual(len(rows), 1)
            self.assertEqual((rows[0]["subscription_status"], rows[0]["setup_paid"], rows[0]["currency"], rows[0]["timezone"]), ("active", 0, "JOD", "Asia/Amman"))
            self.assertGreater(c.execute("SELECT COUNT(*) FROM services WHERE business_id=?", (rows[0]["id"],)).fetchone()[0], 50)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM businesses WHERE name='مكرر'").fetchone()[0], 0)
        self.assertIn(created["password"], created["text"])
        self.assertIn("00962\nرقم الهاتف: 791234567\n", created["text"])
        for typed in ("791234567", "0791234567"):
            laundry = self.flex.app.test_client()
            self.assertTrue(laundry.post("/login", data={"phone_prefix": "00962", "phone": typed, "password": created["password"]}).headers["Location"].endswith("/"), typed)
            self.assertEqual(laundry.get("/").status_code, 200)

    def test_admin_only_flow(self):
        with self.flex.db() as c:
            bid = c.execute("INSERT INTO businesses(name,phone,subscription_status,setup_paid) VALUES('مغسلة التل','+963951000111','pending',0)").lastrowid

        # no public agent pages at all
        public = self.m.app.test_client()
        self.assertEqual(public.get("/agents").status_code, 404)
        self.assertEqual(public.get("/agents/login").status_code, 404)
        self.assertEqual(public.post("/superadmin/agents", data={"full_name": "x"}).status_code, 403)

        admin = self.admin()
        admin.post("/superadmin/agents", data={"_csrf_token": "tok", "full_name": "وكيل سوريا", "phone": "00963900000001", "country": "سوريا", "id_number": "123"})
        # admin request without CSRF is refused
        self.assertEqual(admin.post("/superadmin/agents", data={"full_name": "y", "phone": "1234567890", "country": "سوريا"}).status_code, 403)
        with self.flex.db() as c:
            aid = c.execute("SELECT id FROM agents").fetchone()[0]
            self.assertEqual(c.execute("SELECT COUNT(*) FROM agents").fetchone()[0], 1)

        admin.post(f"/superadmin/agents/{aid}", data={"_csrf_token": "tok", "action": "payment", "business_id": str(bid), "kind": "new", "months": "6", "received": "pending"})
        admin.post(f"/superadmin/agents/{aid}", data={"_csrf_token": "tok", "action": "payment", "business_id": str(bid), "kind": "renew", "months": "3"})
        with self.flex.db() as c:
            b = c.execute("SELECT * FROM businesses WHERE id=?", (bid,)).fetchone()
            self.assertEqual(b["subscription_status"], "active")
            self.assertEqual(b["agent_id"], aid)
            rows = c.execute("SELECT commission,settled FROM agent_commissions ORDER BY id").fetchall()
            self.assertAlmostEqual(rows[0][0], 20 + 91 * 0.35); self.assertEqual(rows[0][1], 0); self.assertEqual(rows[1][1], 1)

        with admin.session_transaction():
            pass
        import flask
        with self.m.app.test_request_context():
            flask.session["is_superadmin"] = True
            ctx = __import__("flex_agents").superadmin_context()
        agent = ctx["flex_agents"][0]
        self.assertIn("wa.me/963900000001", agent["wa_statement"])
        self.assertAlmostEqual(agent["owed"], 152 - 51.85)
        self.assertAlmostEqual(agent["total_paid"], 152 + 46)
        self.assertAlmostEqual(agent["total_mine"], 152 + 46 - 51.85 - 16.1)

        pid = agent["payments"][-1]["id"]
        admin.post(f"/superadmin/agents/{aid}", data={"_csrf_token": "tok", "action": "received", "payment_id": str(pid)})
        with self.flex.db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM agent_commissions WHERE settled=0").fetchone()[0], 0)

if __name__ == "__main__":
    unittest.main()
