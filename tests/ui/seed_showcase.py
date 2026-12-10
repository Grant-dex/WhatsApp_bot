"""Seed a demo database for README screenshots (normal, healthy day of work).

seed_fixture.py deliberately covers edge cases (overdue, failed, unknown,
inactive). This script instead shows what a typical working day looks like:
AI replies, human takeover, proactive follow-ups and upcoming schedules.

All customers, companies and phone numbers are fictional.

Usage:
    python tests/ui/seed_showcase.py <path/to/tenant>/data/customers.db
The target database must exist (start the console once) and be empty.
"""
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

if len(sys.argv) != 2:
    sys.exit(__doc__)
db = Path(sys.argv[1])
assert db.exists(), f"{db} not found; start the console and log in once first"
conn = sqlite3.connect(db)
assert conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 0, \
    "showcase seed requires an empty database"

now = datetime.now()


def ago(minutes: float) -> str:
    return (now - timedelta(minutes=minutes)).isoformat(timespec="seconds")


# (name, company, phone, segment, score, conversation)
# conversation rows: (minutes_ago, direction, send_kind, ai_generated, content)
CUSTOMERS = [
    ("Omar Al-Farsi", "Gulf Power Solutions", "971500000101", "hot", 92, [
        (95, "inbound", "inbound", 0, "Hi, we are building a cold storage site in Dubai. Do you have a 500 kW gas generator?"),
        (94, "outbound", "instant_reply", 1, "Hello Omar! Yes, our 500 kW natural gas genset fits cold storage well. To size it correctly, could you share your peak load, voltage (400V or 480V) and the site's max ambient temperature?"),
        (60, "inbound", "inbound", 0, "Peak load about 420 kW, 400V 50Hz. Summer can reach 46°C."),
        (59, "outbound", "instant_reply", 1, "Thanks! Above 40°C the unit derates about 2% per 5°C, so at 46°C you'd have roughly 480 kW available — still enough headroom for 420 kW. I'll prepare the datasheet and a quotation for you."),
        (35, "outbound", "manual", 0, "Omar, this is Grant from the sales team. I've attached our datasheet. Shall we schedule a call tomorrow to go over the gas supply pressure?"),
        (12, "inbound", "inbound", 0, "Sounds good. 10am Dubai time works for me."),
    ]),
    ("Nguyen Van An", "Mekong Agro Energy", "84900000202", "warm", 78, [
        (300, "inbound", "inbound", 0, "Can your generators run on biogas from our pig farm?"),
        (299, "outbound", "instant_reply", 1, "Yes — we offer a biogas version. It needs at least 50% methane and the gas must be desulfurized first. Do you know the methane content of your biogas?"),
        (40, "inbound", "inbound", 0, "Around 60%. What is the delivery time?"),
    ]),
    ("Siti Rahma", "Nusantara Industrial Park", "62810000303", "warm", 71, [
        (1500, "outbound", "proactive", 1, "Hi Siti, following up on the 1 MW proposal for the industrial park. Have you had a chance to review the parallel operation option?"),
        (1400, "inbound", "inbound", 0, "Yes, management is reviewing it this week."),
        (1399, "outbound", "instant_reply", 1, "Great, thank you! If they have questions about grid synchronization, I'm happy to join a call."),
    ]),
    ("Ahmed Hassan", "Desert Grid Contracting", "966500000404", "hot", 88, [
        (180, "inbound", "inbound", 0, "Please send the price for 2 units of 1000 kW, 60Hz 480V."),
        (179, "outbound", "instant_reply", 1, "Hi Ahmed, noted: 2 × 1000 kW, 480V/60Hz. Will these run in parallel with the grid or in island mode? This affects the control panel configuration."),
        (150, "inbound", "inbound", 0, "Island mode, for an oilfield camp."),
        (149, "outbound", "manual", 0, "Understood, I'll send the quotation with the paralleling panel today."),
    ]),
    ("Ploy Srisuk", "Siam Cold Chain", "66800000505", "new", 55, [
        (25, "inbound", "inbound", 0, "Hello, what is the gas consumption of the 300 kW model at full load?"),
        (24, "outbound", "instant_reply", 1, "Hi Ploy! The 300 kW model uses about 79 m³/h of natural gas at full load. Would you like an estimate of your monthly fuel cost?"),
    ]),
    ("Carlos Mendes", "Andes Mining Services", "56900000606", "cold", 38, [
        (4300, "inbound", "inbound", 0, "We may need gensets next year for a site at 3,200 m altitude."),
        (4299, "outbound", "instant_reply", 1, "Thanks Carlos. Above 1,000 m the output drops about 1% per 100 m, so at 3,200 m we'd plan for roughly 22% derating. Happy to size it once your load is known."),
    ]),
    ("Priya Nair", "Lanka Textile Mills", "94770000707", "warm", 66, [
        (8, "inbound", "inbound", 0, "Do you provide installation support in Sri Lanka?"),
    ]),
]

for cid, (name, company, phone, segment, score, rows) in enumerate(CUSTOMERS, start=1):
    conn.execute(
        "INSERT INTO customers(id, phone, name, company, email, notes, status) VALUES (?,?,?,?,?,?,?)",
        (cid, phone, name, company, f"demo{cid}@example.invalid", "演示数据（虚构客户）", "active"),
    )
    for minutes, direction, kind, ai, content in rows:
        conn.execute(
            "INSERT INTO conversations(customer_id, direction, content, status, send_kind, ai_generated, sent_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (cid, direction, content, "received" if direction == "inbound" else "sent", kind, ai, ago(minutes)),
        )
    conn.execute(
        "INSERT INTO lead_scores(customer_id, score, segment, signals, last_scored_at) VALUES (?,?,?,?,?)",
        (cid, score, segment, "{}", now.isoformat(timespec="seconds")),
    )
    # Upcoming follow-ups spread over the next days (none overdue).
    conn.execute(
        "INSERT INTO follow_up_schedule(customer_id, frequency_days, last_followup_at, next_followup_at, active) "
        "VALUES (?,?,?,?,1)",
        (cid, 7, ago(60 * 24 * 3), (now + timedelta(days=cid % 5, hours=2)).isoformat(timespec="seconds")),
    )

# Today's proactive follow-ups that were delivered.
for cid in (3, 6):
    conn.execute("INSERT INTO sent_followups(customer_id, schedule_id, status, sent_at) VALUES (?,?,?,?)",
                 (cid, cid, "sent", ago(120)))

for title, content in [
    ("燃气发电机组产品手册", "100–1000 kW 机组型号、电压、耗气量与降容规则（演示资料）。"),
    ("项目询盘信息表", "功率、电压、气源条件、海拔与环境温度等询盘要素。"),
    ("安装与运维指南", "安装基础、排烟、燃气管路要求与保养周期。"),
    ("售前常见问题 FAQ", "常用 / 备用功率区别、沼气要求、交货期、并网说明。"),
]:
    conn.execute("INSERT INTO product_docs(title, content) VALUES (?,?)", (title, content))

for i, (cid, product, qty, price, status) in enumerate([
    (1, "500 kW 燃气发电机组", 1, 98000, "confirmed"),
    (4, "1000 kW 燃气发电机组", 2, 176000, "processing"),
    (3, "并机柜", 1, 12500, "shipped"),
    (5, "备件包", 3, 1800, "delivered"),
], start=1):
    conn.execute(
        "INSERT INTO orders(order_no, customer_id, product, quantity, unit_price, total_amount, status, "
        "order_date, delivery_date, currency, notes) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (f"DEMO-{i:03}", cid, product, qty, price, qty * price, status,
         (now - timedelta(days=10 * i)).date().isoformat(),
         (now + timedelta(days=30 - 5 * i)).date().isoformat(), "USD", "演示订单"),
    )

conn.commit()
conn.close()
print("showcase data seeded:", db)
