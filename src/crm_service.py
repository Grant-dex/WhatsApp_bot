"""V12 · CRM 的数据库读写。规则在 crm.py，这里只负责取数、缓存和留痕。"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

import crm
import media
from country_utils import get_country_from_phone
from database import db_write
from v14_schema import db

_RANK = {"A": 0, "B": 1, "C": 2, "D": 3}

# 只收录全国基本用同一时区的国家；美国、巴西、印尼等跨时区的不猜。
_ZONES = {
    "AE": "Asia/Dubai", "SA": "Asia/Riyadh", "QA": "Asia/Qatar", "KW": "Asia/Kuwait", "OM": "Asia/Muscat",
    "BH": "Asia/Bahrain", "IQ": "Asia/Baghdad", "IR": "Asia/Tehran", "JO": "Asia/Amman", "LB": "Asia/Beirut",
    "IL": "Asia/Jerusalem", "TR": "Europe/Istanbul", "YE": "Asia/Aden", "SY": "Asia/Damascus",
    "TH": "Asia/Bangkok", "VN": "Asia/Ho_Chi_Minh", "MY": "Asia/Kuala_Lumpur", "SG": "Asia/Singapore",
    "PH": "Asia/Manila", "MM": "Asia/Yangon", "KH": "Asia/Phnom_Penh", "LA": "Asia/Vientiane",
    "IN": "Asia/Kolkata", "PK": "Asia/Karachi", "BD": "Asia/Dhaka", "LK": "Asia/Colombo", "NP": "Asia/Kathmandu",
    "CN": "Asia/Shanghai", "HK": "Asia/Hong_Kong", "TW": "Asia/Taipei", "JP": "Asia/Tokyo", "KR": "Asia/Seoul",
    "UZ": "Asia/Tashkent", "NG": "Africa/Lagos", "KE": "Africa/Nairobi", "TZ": "Africa/Dar_es_Salaam",
    "UG": "Africa/Kampala", "ET": "Africa/Addis_Ababa", "GH": "Africa/Accra", "EG": "Africa/Cairo",
    "ZA": "Africa/Johannesburg", "MA": "Africa/Casablanca", "DZ": "Africa/Algiers", "TN": "Africa/Tunis",
    "ML": "Africa/Bamako", "SN": "Africa/Dakar", "ZM": "Africa/Lusaka", "ZW": "Africa/Harare", "AO": "Africa/Luanda",
    "GB": "Europe/London", "DE": "Europe/Berlin", "FR": "Europe/Paris", "IT": "Europe/Rome", "NL": "Europe/Amsterdam",
    "PL": "Europe/Warsaw", "CO": "America/Bogota", "PE": "America/Lima", "AR": "America/Argentina/Buenos_Aires",
    "VE": "America/Caracas", "BO": "America/La_Paz",
}


def local_time(phone: str) -> Optional[dict]:
    info = get_country_from_phone(phone or "")
    zone = _ZONES.get(info.get("region") or "")
    if not zone or not info.get("is_valid"):
        return {"country": info["country_name"], "time": None, "night": False} if info.get("country_name") else None
    now = datetime.now(ZoneInfo(zone))
    return {"country": info["country_name"], "time": now.strftime("%H:%M"), "night": now.hour >= 21 or now.hour < 8}


def _messages(conn, ids: Optional[list[int]] = None, limit: int = 60) -> dict[int, list[dict]]:
    where, args = "", []
    if ids is not None:
        if not ids:
            return {}
        where, args = f"WHERE customer_id IN ({','.join('?' * len(ids))})", list(ids)
    rows = conn.execute(
        f"""SELECT id,customer_id,direction,content,sent_at,status,message_type,ai_generated,send_kind FROM (
              SELECT *, ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY sent_at DESC,id DESC) AS n
              FROM conversations {where}) WHERE n<=? ORDER BY sent_at,id""", (*args, limit)).fetchall()
    result: dict[int, list[dict]] = {}
    for r in rows:
        result.setdefault(r["customer_id"], []).append(dict(r))
    return result


def rows(ids: Optional[list[int]] = None, now: Optional[datetime] = None) -> list[dict]:
    """每位客户一行：级别、阶段、需求、下一步。结果按今天的日期缓存。"""
    now = now or datetime.now()
    conn = db()
    where, args = "", []
    if ids is not None:
        if not ids:
            return []
        where, args = f"WHERE c.id IN ({','.join('?' * len(ids))})", list(ids)
    people = [dict(r) for r in conn.execute(
        f"""SELECT c.*, p.stage,p.stage_by,p.stage_at,p.grade_manual,p.grade_reason,p.owner_email,p.snooze_until,
                   p.follow_stop,p.calc_key,p.calc FROM customers c
            LEFT JOIN crm_profile p ON p.customer_id=c.id {where} ORDER BY c.id""", args)]
    chats = _messages(conn, ids)
    orders: dict[int, list[dict]] = {}
    for r in conn.execute("SELECT id,customer_id,status,updated_at,created_at FROM orders"):
        orders.setdefault(r["customer_id"], []).append(dict(r))
    out, writes = [], []
    for c in people:
        msgs, mine = chats.get(c["id"], []), orders.get(c["id"], [])
        key = json.dumps([crm.RULES, now.date().isoformat(), len(msgs), msgs[-1]["id"] if msgs else 0,
                          msgs[-1]["status"] if msgs else "", c["company"] or "",
                          [(o["id"], o["status"]) for o in mine]])
        stage = c["stage"] or "new"
        if c["calc_key"] == key and c["calc"]:
            calc = json.loads(c["calc"])
        else:
            calc = crm.evaluate(msgs, c["company"] or "", now)
            # 人工改过阶段后，只看之后的新消息和新订单。老客户回头询价时，
            # 旧订单不会又把他推回“成交”。
            since = c["stage_at"] if c["stage_by"] == "manual" else None
            target = crm.advance(stage, crm.suggest_stage(
                [m for m in msgs if not since or m["sent_at"] > since], calc["facts"],
                [o for o in mine if not since or (o["created_at"] or "") > since]))
            writes.append((c["id"], stage, target, key, calc))
            if target != stage:
                c["stage_by"], c["stage_at"] = "auto", now.isoformat(timespec="seconds")
            stage = target
        grade = c["grade_manual"] or calc["grade"]
        plan = crm.follow_plan(msgs, grade, stage, c["status"], now, c["snooze_until"], c["follow_stop"])
        last = msgs[-1] if msgs else None
        out.append({
            "id": c["id"], "name": "未公开号码的客户" if c["name"] == c["phone"] and c["phone"].endswith("@lid") else c["name"], "phone": c["phone"], "company": c["company"] or "",
            "status": c["status"], "notes": c["notes"] or "", "ai_paused_until": c.get("ai_paused_until"),
            "grade": grade, "auto_grade": calc["grade"], "grade_manual": c["grade_manual"],
            "grade_label": crm.GRADES[grade][0], "score": calc["score"], "stage": stage,
            "stage_label": crm.STAGES[stage], "stage_by": c["stage_by"] or "auto", "stage_at": c["stage_at"],
            "owner": c["owner_email"], "facts": calc["facts"], "missing": calc["missing"], "parts": calc["parts"],
            "veto": calc["veto"], "stop": calc["stop"], "plan": plan, "orders": len(mine),
            "last": {"text": last["content"], "at": last["sent_at"], "dir": last["direction"], "id": last["id"],
                     "status": last["status"], "type": last["message_type"]} if last else None,
        })
    if writes:
        _store(writes, now)
    return out


def _store(writes, now: datetime) -> None:
    stamp = now.isoformat(timespec="seconds")
    with db_write() as w:
        for cid, before, stage, key, calc in writes:
            if not w.execute("SELECT 1 FROM customers WHERE id=?", (cid,)).fetchone():
                continue
            w.execute("""INSERT INTO crm_profile(customer_id,calc_key,calc) VALUES(?,?,?)
                ON CONFLICT(customer_id) DO UPDATE SET calc_key=excluded.calc_key,calc=excluded.calc""",
                      (cid, key, json.dumps(calc, ensure_ascii=False)))
            if stage != before and w.execute(
                    "UPDATE crm_profile SET stage=?,stage_by='auto',stage_at=? WHERE customer_id=? AND stage=?",
                    (stage, stamp, cid, before)).rowcount:
                w.execute("INSERT INTO crm_stage_log(customer_id,from_stage,to_stage,actor,reason,at) VALUES(?,?,?,?,?,?)",
                          (cid, before, stage, "系统", "根据聊天和订单自动判断", stamp))
            # 旧页面读取 lead_scores，保持两边一致
            w.execute("""INSERT INTO lead_scores(customer_id,score,segment,signals,last_scored_at) VALUES(?,?,?,'{}',?)
                ON CONFLICT(customer_id) DO UPDATE SET score=excluded.score,segment=excluded.segment,
                last_scored_at=excluded.last_scored_at,updated_at=excluded.last_scored_at""",
                      (cid, calc["score"], crm.SEGMENT[calc["grade"]], stamp))


def rescore() -> list[dict]:
    """忽略缓存，全部重算一遍。"""
    db()
    with db_write() as w:
        w.execute("UPDATE crm_profile SET calc_key=NULL")
    return rows()


def queue(everyone: list[dict], now: Optional[datetime] = None) -> list[dict]:
    """今天要处理的：先按级别，同级里先回复再跟进。
    两天内的询盘先回，等得久的在前；超过两天的排在后面，越新越靠前，因为拖得越久越难救回来。"""
    todo = [r for r in everyone if r["plan"]["state"] in ("reply", "due") and not r["plan"].get("stale")]
    hot = (now or datetime.now()) - timedelta(days=2)

    def place(r):
        at = crm._dt(r["plan"].get("since") or r["plan"].get("due")) or hot
        waiting = r["plan"]["state"] == "reply"
        cold = waiting and at < hot
        return _RANK[r["grade"]], not waiting, cold, -at.timestamp() if cold else at.timestamp()

    return sorted(todo, key=place)


def shelved(everyone: list[dict]) -> list[dict]:
    """搁置太久的单独一组：不和新询盘抢位置，也不会悄悄消失。最近的在前。"""
    old = [r for r in everyone if r["plan"]["state"] in ("reply", "due") and r["plan"].get("stale")]
    old.sort(key=lambda r: r["last"]["at"], reverse=True)
    return sorted(old, key=lambda r: _RANK[r["grade"]])


def desk(seen: str = "") -> dict:
    """seen 是页面手里那一份的指纹。没有变化时只回一个标记，不重复传整张名单。"""
    data = _desk()
    mark = hashlib.md5(json.dumps(data, ensure_ascii=False, sort_keys=True).encode(), usedforsecurity=False).hexdigest()
    return {"same": True, "v": mark} if seen == mark else {**data, "v": mark}


def _desk() -> dict:
    everyone = rows()
    todo, old = queue(everyone), shelved(everyone)
    order = {r["id"]: n for n, r in enumerate(todo + old)}
    active = [r for r in everyone if r["last"]]
    active.sort(key=lambda r: r["last"]["at"], reverse=True)
    return {
        "todo": [r["id"] for r in todo], "shelved": [r["id"] for r in old],
        "counts": {"reply": sum(r["plan"]["state"] == "reply" for r in todo),
                   "due": sum(r["plan"]["state"] == "due" for r in todo), "customers": len(everyone)},
        "rows": [_brief(r) for r in sorted(active, key=lambda r: order.get(r["id"], 10 ** 9))],
    }


def _brief(r: dict) -> dict:
    keep = ("id", "name", "phone", "company", "status", "grade", "grade_label", "score", "stage", "stage_label",
            "owner", "plan", "last", "ai_paused_until", "missing", "orders")
    item = {k: r[k] for k in keep}
    item["needs"] = {k: v["value"] for k, v in r["facts"].items()}
    return item


def board() -> dict:
    everyone = rows()
    return {"stages": [{"key": k, "label": v, "count": sum(r["stage"] == k for r in everyone)}
                       for k, v in crm.STAGES.items()],
            "rows": [_brief(r) for r in sorted(everyone, key=lambda r: (_RANK[r["grade"]], -r["score"]))]}


_OPEN_ORDERS = ("confirmed", "processing", "shipped")


def overview(days: int = 7, now: Optional[datetime] = None) -> dict:
    """总览页：待办、七天来信与回复、级别分布、客户当地时间。"""
    now = now or datetime.now()
    everyone, conn = rows(), db()
    since = (now.date() - timedelta(days=days - 1)).isoformat()
    counts = {(r["d"], r["direction"]): r["n"] for r in conn.execute(
        """SELECT substr(sent_at,1,10) AS d, direction, COUNT(*) AS n FROM conversations
           WHERE sent_at>=? AND (direction='inbound' OR status='sent') GROUP BY d, direction""", (since,))}
    series = []
    for n in range(days):
        d = (now.date() - timedelta(days=days - 1 - n)).isoformat()
        series.append({"day": d, "in": counts.get((d, "inbound"), 0), "out": counts.get((d, "outbound"), 0)})
    known = [r for r in everyone if r["last"] and r["status"] == "active"]
    clock, todo = [], queue(everyone)
    first = {r["id"]: n for n, r in enumerate(todo)}  # 先放今天要联系的人
    for r in sorted(known, key=lambda r: (first.get(r["id"], 10 ** 9), _RANK[r["grade"]], -r["score"])):
        local = local_time(r["phone"])
        if local and local["time"] and len(clock) < 12:
            clock.append({"id": r["id"], "name": r["name"], "grade": r["grade"], **local})
    recent = sorted(known, key=lambda r: r["last"]["at"], reverse=True)
    marks = ",".join("?" * len(_OPEN_ORDERS))
    return {
        "reply": [_brief(r) for r in todo if r["plan"]["state"] == "reply"][:5],
        "follow": [_brief(r) for r in todo if r["plan"]["state"] == "due"][:5],
        "recent": [_brief(r) for r in recent[:5]], "series": series, "clock": clock,
        "grades": {g: sum(r["grade"] == g for r in everyone) for g in crm.GRADES},
        "counts": {"todo": len(todo), "shelved": len(shelved(everyone)), "key": sum(r["grade"] == "A" for r in todo), "today": series[-1]["in"],
                   "customers": len(everyone), "orders": conn.execute(
                       f"SELECT COUNT(*) FROM orders WHERE status IN ({marks})", _OPEN_ORDERS).fetchone()[0]},
    }


def detail(cid: int, limit: int = 200) -> Optional[dict]:
    found = rows([cid])
    if not found:
        return None
    r, conn = found[0], db()
    msgs = _messages(conn, [cid], limit + 1).get(cid, [])
    r["more"] = len(msgs) > limit
    msgs = msgs[-limit:]
    if r["plan"]["state"] in ("due", "scheduled"):
        r["plan"]["draft"] = crm.follow_draft(msgs, r, r["stage"], r["plan"]["step"], r["name"])
    r["local"] = local_time(r["phone"])
    media.attach(msgs)
    r["messages"] = msgs
    r["order_list"] = [dict(x) for x in conn.execute(
        "SELECT id,order_no,product,quantity,total_amount,currency,status,delivery_date FROM orders "
        "WHERE customer_id=? ORDER BY id DESC", (cid,))]
    r["log"] = [dict(x) for x in conn.execute(
        "SELECT from_stage,to_stage,actor,reason,at FROM crm_stage_log WHERE customer_id=? ORDER BY id DESC LIMIT 20", (cid,))]
    r["fact_labels"], r["stages"] = crm.FACT_LABELS, crm.STAGES
    return r


def _profile(w, cid: int):
    if not w.execute("SELECT 1 FROM customers WHERE id=?", (cid,)).fetchone():
        raise LookupError("客户不存在")
    w.execute("INSERT OR IGNORE INTO crm_profile(customer_id) VALUES(?)", (cid,))
    return w.execute("SELECT * FROM crm_profile WHERE customer_id=?", (cid,)).fetchone()


def set_stage(cid: int, stage: str, actor: str, reason: str = "") -> None:
    if stage not in crm.STAGES:
        raise ValueError("没有这个阶段")
    if stage == "lost" and not reason.strip():
        raise ValueError("请写一句丢单原因，以后复盘用得上")
    db()
    now = datetime.now().isoformat(timespec="seconds")
    with db_write() as w:
        p = _profile(w, cid)
        if p["stage"] == stage:
            return
        w.execute("UPDATE crm_profile SET stage=?,stage_by='manual',stage_at=? WHERE customer_id=?", (stage, now, cid))
        w.execute("INSERT INTO crm_stage_log(customer_id,from_stage,to_stage,actor,reason,at) VALUES(?,?,?,?,?,?)",
                  (cid, p["stage"], stage, actor, reason.strip()[:200], now))


def set_grade(cid: int, grade: Optional[str], reason: str = "") -> None:
    if grade is not None and grade not in crm.GRADES:
        raise ValueError("级别只能是 A、B、C、D")
    db()
    with db_write() as w:
        _profile(w, cid)
        w.execute("UPDATE crm_profile SET grade_manual=?,grade_reason=? WHERE customer_id=?",
                  (grade, reason.strip()[:200] or None, cid))


def set_owner(cid: int, email: Optional[str]) -> None:
    db()
    with db_write() as w:
        _profile(w, cid)
        w.execute("UPDATE crm_profile SET owner_email=? WHERE customer_id=?", (email or None, cid))


def set_follow(cid: int, action: str, days: int = 1) -> None:
    current = rows([cid])
    if not current:
        raise LookupError("客户不存在")
    cycle = current[0]["plan"].get("cycle")
    with db_write() as w:
        _profile(w, cid)
        if action == "snooze":
            if not 1 <= days <= 90:
                raise ValueError("推迟天数要在 1 到 90 之间")
            until = (datetime.now() + timedelta(days=days)).isoformat(timespec="minutes")
            w.execute("UPDATE crm_profile SET snooze_until=?,follow_stop=NULL WHERE customer_id=?", (until, cid))
        elif action == "stop":
            if not cycle:
                raise ValueError("现在没有需要停止的提醒")
            w.execute("UPDATE crm_profile SET follow_stop=? WHERE customer_id=?", (cycle, cid))
        elif action == "resume":
            w.execute("UPDATE crm_profile SET follow_stop=NULL,snooze_until=NULL WHERE customer_id=?", (cid,))
        else:
            raise ValueError("没有这个操作")


def create_customer(name: str, phone: str, company: str = "", notes: str = "") -> int:
    name, digits = name.strip(), "".join(ch for ch in phone if ch.isdigit())
    if not name or not 6 <= len(digits) <= 15:
        raise ValueError("请填写姓名和带国家区号的电话")
    db()
    with db_write() as w:
        if w.execute("SELECT 1 FROM customers WHERE replace(phone,'+','')=?", (digits,)).fetchone():
            raise ValueError("这个电话已经有客户了")
        return w.execute("INSERT INTO customers(phone,name,company,notes) VALUES(?,?,?,?)",
                         (digits, name[:80], company.strip()[:120], notes.strip()[:1000])).lastrowid


def agreement() -> dict:
    """人工改过或确认过级别的客户里，自动分级说对了多少。这是真实数据，不是合成题。"""
    pairs = [(r["grade_manual"], r["auto_grade"]) for r in rows() if r["grade_manual"]]
    return {"checked": len(pairs), "agree": sum(a == b for a, b in pairs)}
