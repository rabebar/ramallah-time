"""Made-up customers and orders for trying FLEX out, and their complete removal.

Every demo customer carries DEMO_MARK in customers.notes; removal touches only those customers,
their orders, and expenses with DEMO_EXPENSE_NOTE. Real customers are never read or changed.
"""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

DEMO_MARK = "flex-demo"
DEMO_EXPENSE_NOTE = "بيانات تجريبية"
# 05000000xx is not a working mobile range with +970, so a WhatsApp button never reaches a stranger.
CUSTOMERS = (
    ("سامر أحمد علي حسن", "الماصيون"), ("ليلى محمود يوسف سالم", "البالوع"), ("كريم ناصر عمر زيد", "عين مصباح"),
    ("هدى سليم جابر عودة", "الطيرة"), ("رنا سامي كمال عيسى", "البيرة"), ("ماهر خالد فؤاد منصور", "بيتونيا"),
    ("دانا وليد حسني شاهين", "أم الشرايط"), ("نضال رائد توفيق حمد", "سطح مرحبا"),
)
# customer, status, minutes from now until due, age in days, share paid, pieces: (name, treatment, quantity, handed over)
ORDERS = (
    (0, "جاهز", -70, 1, 1, (("قميص", "غسيل وكوي", 5, 0), ("بنطال قماش", "كوي فقط", 2, 0))),
    (1, "جاهز", 45, 1, 0.5, (("فستان سهرة", "تنظيف جاف", 1, 0),)),
    (2, "قيد التنظيف", 120, 1, 0, (("سجاد", "حسب الوصف", 6, 0),)),
    (3, "تسليم جزئي", 180, 2, 0.5, (("قميص", "غسيل وكوي", 4, 2), ("بدلة قطعتان", "تنظيف جاف", 1, 1), ("لحاف مزدوج", "حسب الوصف", 1, 0))),
    (4, "مستلم", 240, 0, 0, (("شرشف مزدوج", "حسب الوصف", 3, 0), ("منشفة", "حسب الوصف", 6, 0))),
    (5, "تم التسليم", -150, 2, 1, (("جاكيت / بليزر", "تنظيف جاف", 2, 2),)),
    (6, "مستلم", 24 * 60, 0, 0.3, (("معطف", "تنظيف جاف", 1, 0), ("وشاح / شال", "غسيل فقط", 2, 0))),
    (7, "قيد التنظيف", 2 * 24 * 60, 0, 0, (("ستائر ثقيلة", "حسب الوصف", 8, 0),)),
    (0, "تم التسليم", -3 * 24 * 60, 5, 1, (("بطانية مزدوج", "حسب الوصف", 2, 2),)),
    (1, "تم التسليم", -2 * 24 * 60, 4, 1, (("بلوزة", "غسيل وكوي", 3, 3), ("تنورة", "غسيل وكوي", 1, 1))),
)
DEMO_ORDERS = "SELECT id FROM orders WHERE business_id=? AND customer_id IN (SELECT id FROM customers WHERE business_id=? AND notes=?)"


def clear_demo(connection, business_id):
    """Remove the demo data only. Returns how many demo customers there were."""
    scope = (business_id, business_id, DEMO_MARK)
    for table in ("order_deliveries", "payments", "order_items"):
        connection.execute(f"DELETE FROM {table} WHERE order_id IN ({DEMO_ORDERS})", scope)
    connection.execute(f"DELETE FROM orders WHERE id IN ({DEMO_ORDERS})", scope)
    connection.execute("DELETE FROM expenses WHERE business_id=? AND note=?", (business_id, DEMO_EXPENSE_NOTE))
    return connection.execute("DELETE FROM customers WHERE business_id=? AND notes=?", (business_id, DEMO_MARK)).rowcount


def fill_demo(connection, business_id, timezone, decimals, now=None):
    """(Re)fill one laundry with demo data dated around the present moment. Returns (customers, orders)."""
    clear_demo(connection, business_id)
    now = (now or datetime.now(ZoneInfo(timezone)).replace(tzinfo=None)).replace(second=0, microsecond=0)
    stamp = lambda moment: moment.strftime("%Y-%m-%d %H:%M:%S")
    prices = {(r["name"], r["treatment"]): r for r in connection.execute(
        "SELECT * FROM services WHERE business_id IS NULL OR business_id=? ORDER BY business_id IS NOT NULL", (business_id,))}
    ids = []
    for index, (name, area) in enumerate(CUSTOMERS, 1):
        phone = f"+97050000{index:04d}"
        ids.append(connection.execute(
            "INSERT INTO customers(business_id,name,phone,display_phone,address,notes,created_at) VALUES(?,?,?,?,?,?,?)",
            (business_id, name, f"{business_id}:{phone}", phone, area, DEMO_MARK, stamp(now - timedelta(days=6)))).lastrowid)
    for customer, status, minutes, age, share, pieces in ORDERS:
        due = now + timedelta(minutes=minutes)
        if abs(minutes) < 24 * 60:  # "today" stays today, however late it is
            due = min(max(due, now.replace(hour=0, minute=5)), now.replace(hour=23, minute=55))
        created = min(now - timedelta(days=age, minutes=20), due - timedelta(hours=3)) if age else now - timedelta(minutes=20)
        order_id = connection.execute(
            "INSERT INTO orders(business_id,customer_id,status,due_date,created_at,delivered_at) VALUES(?,?,?,?,?,?)",
            (business_id, ids[customer], status, due.strftime("%Y-%m-%dT%H:%M"), stamp(created),
             stamp(min(due, now)) if status == "تم التسليم" else None)).lastrowid
        total = 0
        for name, treatment, quantity, gone in pieces:
            service = prices.get((name, treatment))
            if not service:  # this laundry renamed or removed it
                continue
            label = name if treatment == "حسب الوصف" else f"{name} — {treatment}"
            line = quantity * service["price"]
            total += line
            item_id = connection.execute(
                """INSERT INTO order_items(order_id,service_id,service_name,quantity,unit,unit_price,line_total,item_note,delivered_qty)
                   VALUES(?,?,?,?,?,?,?,'',?)""",
                (order_id, service["id"] if service["business_id"] else None, label, quantity, service["unit"], service["price"], line, gone)).lastrowid
            if gone:
                connection.execute(
                    """INSERT INTO order_deliveries(business_id,order_id,batch,order_item_id,service_name,unit,quantity,delivered_at)
                       VALUES(?,?,1,?,?,?,?,?)""",
                    (business_id, order_id, item_id, label, service["unit"], gone, stamp(min(due, now))))
        paid = round(total * share, decimals)
        connection.execute("UPDATE orders SET order_no=?,subtotal=?,total=?,paid=? WHERE id=?", (f"FLEX-{order_id:06d}", total, total, paid, order_id))
        if paid:
            connection.execute(
                "INSERT INTO payments(business_id,order_id,amount,payment_method,paid_at,note) VALUES(?,?,?,?,?,'')",
                (business_id, order_id, paid, "بطاقة" if customer == 1 else "نقدي",
                 stamp(min(due, now) if status == "تم التسليم" else max(created, now.replace(hour=0, minute=1)))))
    connection.execute(
        "INSERT INTO expenses(business_id,expense_date,category,amount,note,created_at) VALUES(?,?,?,?,?,?)",
        (business_id, now.date().isoformat(), "مواد تنظيف", round(prices[("قميص", "غسيل وكوي")]["price"] * 2, decimals), DEMO_EXPENSE_NOTE, stamp(now)))
    return len(ids), len(ORDERS)
