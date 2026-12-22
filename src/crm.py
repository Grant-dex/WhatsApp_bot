"""V12 · CRM：需求识别、客户分级、销售阶段、按级别跟进。

分级只看客户说清楚了什么、想不想买，不看聊了多少句。全部是本地规则：
没有大模型费用，每一分都能说出理由，并指向客户的原话。
这里没有任何发送能力，跟进只产出“该跟进谁”和一段草稿。
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import Iterable, Optional

RULES = 3  # 规则版本号，改规则时加一，缓存会自动失效

# ── 需求要素 ────────────────────────────────────────────────────────────

FACT_LABELS = {"power": "功率", "fuel": "气源", "electrical": "电压 / 频率",
               "duty": "使用方式", "quantity": "数量", "site": "使用场景"}
FACT_POINTS = {"power": 13, "fuel": 9, "electrical": 7, "duty": 4, "quantity": 4, "site": 8}

_NUM = r"\d[\d,]*(?:\.\d+)?"
_POWER = re.compile(rf"(?:(?<=\dx)|(?<![A-Za-z0-9.]))({_NUM})\s*(?:-\s*)?(kwe?|kva|mwe?|mva|kilowatts?|megawatts?|千瓦|兆瓦)(?![a-z])", re.I)
_LOAD = re.compile(r"(?:常用负荷|日常负荷|平均负荷|负荷|负载|峰值|启动|(?:average|normal|running|base|peak|max(?:imum)?|starting)\s+(?:load|demand))"
                   r"\s*(?:is|of|about|around|约|大概|为|是|:|：)?\s*\d[\d,.]*\s*(?:kw|千瓦|kva|mw|兆瓦)", re.I)
_SCALE = {"mw": "MW", "mwe": "MW", "mva": "MVA", "megawatt": "MW", "megawatts": "MW", "兆瓦": "MW", "kva": "kVA"}
_FUELS = [
    ("沼气", r"\bbio-?gas\b|\bmethane\b|\bdigester\b|沼气|甲烷|\bbiog[aá]s\b"),
    ("填埋气", r"\blandfill gas\b|填埋气"),
    ("伴生气", r"\bassociated gas\b|\bflare gas\b|伴生气"),
    ("LPG", r"\blpg\b|\bpropane\b|液化石油气|丙烷"),
    ("LNG / CNG", r"\b[lc]ng\b"),
    ("天然气", r"\bnatural[- ]gas\b|\bng\b(?!-)|天然气|\bgas natural\b"),
    ("燃气", r"\bgas (?:engine|generator|genset|unit)s?\b|燃气"),
]
_HZ = re.compile(r"(?<!\d)([56]0)\s*(?:hz|赫兹)", re.I)
_VOLT = re.compile(r"(?<![\d.])(\d{3}(?:/\d{3})?\s*v(?:ac|olts?)?|\d{1,2}(?:\.\d)?\s*kv)(?![a-z])|(\d{3}\s*伏)", re.I)
_DUTIES = [
    ("并网 / 并机", r"\bparallel\b|\bgrid[- ](?:tied|parallel|connected)\b|并网|并机"),
    ("孤岛运行", r"\bisland(?:ed)?(?: mode)?\b|\boff-?grid\b|孤岛|离网"),
    ("备用", r"\bstand-?by\b|\bback-?up\b|\bemergency power\b|备用|应急"),
    ("连续 / 常用", r"\bcontinuous\b|\bprime\b|\bbase ?load\b|\b24\s*(?:h|hours|/7)|连续|常用|24\s*小时"),
]
_QTY = re.compile(r"(?<![A-Za-z0-9.])(\d{1,3}|one|two|three|four|five)\s*(?:x\s*(?=\d)|sets?\b|units?\b|pcs\b|pieces\b|nos\b|(?:\w+ ){0,2}(?:gensets|generators|sets)\b)|(\d{1,3}|[一两二三四五六七八九十])\s*(?:台|套)|(?<![A-Za-z0-9.])(\d{1,2})\s*[x×]\s*\d", re.I)
_COUNT = {w: n for n, words in enumerate((["一", "one"], ["两", "二", "two"], ["三", "three"], ["四", "four"], ["五", "five"],
          ["六"], ["七"], ["八"], ["九"], ["十"]), 1) for w in words}
_SITE = re.compile(
    r"\b(?:farm|factory|plant|mill|hospital|hotel|resort|mine|mining|oil ?field|camp|data ?cent(?:er|re)|"
    r"greenhouse|cold storage|warehouse|school|university|mall|refinery|landfill|brewery|dairy|site|project|"
    r"industrial park|power station|mina|f[aá]brica|granja|planta)\b|"
    r"工厂|厂房|养殖场|养猪场|猪场|牧场|农场|医院|酒店|矿山|矿区|油田|营地|数据中心|温室|冷库|仓库|学校|商场|"
    r"填埋场|污水厂|园区|项目|工地", re.I)

# ── 采购动作与真实性 ────────────────────────────────────────────────────

_INTENT = [
    ("要下单或付款", 20, r"\b(?:place (?:an|the) order|go ahead|proforma|purchase order|\bpo\b|send (?:the |me the )?contract|bank details|deposit|down payment|we(?:'ll| will) (?:take|buy|order))\b|下单|定金|订金|合同|付款|形式发票"),
    ("询价", 14, r"\b(?:quot(?:e|ation)|rfq|price|pricing|cost|how much|cif|fob|precio|cotizaci[oó]n)\b|报价|价格|多少钱|什么价|询价"),
    ("问交期", 7, r"\b(?:deliver(?:y|ed)|lead ?time|ship(?:ping|ment)?|how soon|when can|plazo de entrega)\b|交期|交货|多久能|发货期"),
    ("要技术资料", 4, r"\b(?:data ?sheet|technical|specs?|specifications?|drawing)\b|技术参数|规格书|图纸"),
    ("约沟通", 6, r"\b(?:schedule a call|video call|meeting|visit your factory|zoom|\d{1,2}\s*(?:am|pm)\b.*\btime)\b|开会|视频会议|来厂|参观"),
]
_TIMELINE = re.compile(
    r"\b(?:urgent(?:ly)?|asap|as soon as possible|this (?:week|month|quarter)|next (?:week|month|\w+day)|tender|bid(?:ding)?|"
    r"before (?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*|within \d+ (?:days|weeks|months)|deadline)\b|"
    r"紧急|尽快|急需|本周|这个月|本月|下周|下个月|下月|招标|投标|截止", re.I)
_LATER = re.compile(r"\bnext year\b|\b(?:maybe|may|might) (?:need|in 20\d\d)|\bjust looking\b|\bin the future\b|\bno hurry\b|\bin 20(?:2[89]|3\d)\b|明年|以后再说|先了解|随便看看", re.I)
_STOP = re.compile(r"\b(?:stop (?:messag|contact|send)\w*|unsubscribe|not interested|do not contact|don'?t contact|remove me|wrong number)\b|别再发|不要再发|不要联系|别联系|退订|不感兴趣|发错了|打错了", re.I)
_NOISE = re.compile(
    r"\b(?:we are (?:a |an )?(?:professional |leading )?(?:manufacturer|supplier|factory|forwarder)|be your supplier|we (?:offer|provide|supply) (?:the )?(?:best|good|cheap)|"
    r"seo|google (?:first )?(?:page|ranking)|freight rates?|web(?:site)? design|job vacanc\w*|vacancy|hiring|my (?:cv|resume)|"
    r"(?:won|win) \$?\d+|click the link|lottery|crypto|thesis|dissertation|homework|i(?:'m| am) a student)\b|"
    r"代运营|推广服务|找工作|应聘|求职|招聘吗|货代|海运报价给您|论文|中奖|贷款", re.I)

GRADES = {"A": ("重点客户", 60), "B": ("有潜力", 30), "C": ("先培养", 8), "D": ("暂不跟进", 0)}
SEGMENT = {"A": "hot", "B": "warm", "C": "cold", "D": "dormant"}

STAGES = {"new": "新询盘", "qualify": "需求确认", "selected": "已选型", "quoted": "已报价",
          "won": "成交", "lost": "丢单"}
_ORDER = {k: n for n, k in enumerate(STAGES)}

# 每次间隔天数：客户没回时，下一次跟进与上一次联系相隔多久
CADENCE = {"A": (1, 3, 7), "B": (2, 6, 14), "C": (7, 21), "D": ()}
TOUCH_GAP = timedelta(hours=12)  # 12 小时内连发几条算同一次联系


def _dt(value) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(str(value)).replace(tzinfo=None)
    except (TypeError, ValueError):
        return None


def extract_facts(messages: Iterable[dict]) -> dict:
    """从客户自己的话里找需求要素。后说的覆盖先说的，保留来源消息编号。"""
    facts: dict = {}

    def put(key, value, m):
        facts[key] = {"value": value, "source": m.get("id"), "quote": m["content"].strip()[:160]}

    for m in messages:
        if m["direction"] != "inbound" or m.get("message_type", "text") != "text":
            continue
        t = m["content"] or ""
        # 常用负荷、峰值、启动功率是现场条件，不是要买的功率。只说了负荷时才拿它当需求
        found = _POWER.findall(_LOAD.sub(" ", t)) or _POWER.findall(t)
        hits = [(n, _SCALE.get(u.lower(), "kW")) for n, u in found]
        if hits:
            put("power", " / ".join(dict.fromkeys(f"{n.replace(',', '')} {u}" for n, u in hits[:2])), m)
        for name, pattern in _FUELS:
            if re.search(pattern, t, re.I):
                if not (name == "燃气" and "fuel" in facts):
                    put("fuel", name, m)
                break
        electrical = [f"{v} Hz" for v in dict.fromkeys(_HZ.findall(t))]
        volts = [(a or b).strip() for a, b in _VOLT.findall(t)]
        if volts or electrical:
            old = facts.get("electrical", {}).get("value", "").split(" · ")
            keep_v = volts[:1] or [x for x in old if x and "Hz" not in x]
            keep_h = electrical[:1] or [x for x in old if "Hz" in x]
            put("electrical", " · ".join(keep_v + keep_h), m)
        for name, pattern in _DUTIES:
            if re.search(pattern, t, re.I):
                put("duty", name, m)
                break
        q = _QTY.search(t)
        if q:
            n = next(g for g in q.groups() if g).lower()
            put("quantity", f"{_COUNT.get(n, n)} 台", m)
        s = _SITE.search(t)
        if s:
            put("site", s.group(0), m)
    return facts


def evaluate(messages: list[dict], company: str = "", now: Optional[datetime] = None) -> dict:
    """分级。messages 按时间正序，每条含 direction/content/sent_at（可选 id/status）。"""
    now = now or datetime.now()
    facts = extract_facts(messages)
    inbound = [m for m in messages if m["direction"] == "inbound"]
    text = "\n".join(m["content"] or "" for m in inbound)
    last_text = inbound[-1]["content"] or "" if inbound else ""

    need = sum(FACT_POINTS[k] for k in facts)
    intents = [(name, pts) for name, pts, p in _INTENT if re.search(p, text, re.I)]
    intent = min(sum(p for _, p in intents), 35)
    real, real_why = 0, []
    if company and company.strip():
        real += 4
        real_why.append("留了公司名")
    if _TIMELINE.search(text):
        real += 6
        real_why.append("有明确时间")
    last = max((d for d in (_dt(m["sent_at"]) for m in inbound) if d), default=None)
    days = (now - last).total_seconds() / 86400 if last else None
    fresh = 0 if days is None else 10 if days <= 3 else 6 if days <= 14 else 3 if days <= 30 else 0

    parts = [
        {"key": "need", "label": "需求清楚", "points": need, "max": 45,
         "why": "已说明" + "、".join(FACT_LABELS[k] for k in FACT_LABELS if k in facts) if facts else "还没说清楚要什么"},
        {"key": "intent", "label": "采购动作", "points": intent, "max": 35,
         "why": "、".join(n for n, _ in intents) or "还没有询价等动作"},
        {"key": "real", "label": "项目真实", "points": real, "max": 10,
         "why": "、".join(real_why) or "没有公司或时间信息"},
        {"key": "fresh", "label": "最近联系", "points": fresh, "max": 10,
         "why": "客户还没来过消息" if days is None else "今天" if days < 1 else f"{int(days)} 天前"},
    ]
    score = sum(p["points"] for p in parts)
    veto = None
    if _STOP.search(last_text):
        veto = "客户要求停止联系或发错人"
    elif _NOISE.search(text) and "power" not in facts:
        veto = "看起来不是买家（推销、求职或咨询论文）"
    elif days is not None and days > 60:
        veto = f"客户 {int(days)} 天没有消息"
    elif _LATER.search(text) and score >= GRADES["B"][1]:
        score = GRADES["B"][1] - 1
        parts.append({"key": "later", "label": "时间较远", "points": 0, "max": 0, "why": "客户说以后再考虑"})
    if veto:
        score = min(score, GRADES["C"][1] - 1)
    grade = next(g for g, (_, floor) in GRADES.items() if score >= floor)
    return {"grade": grade, "score": score, "parts": parts, "veto": veto, "facts": facts,
            "missing": [k for k in ("power", "fuel", "electrical", "duty") if k not in facts],
            "stop": bool(_STOP.search(last_text)), "rules": RULES}


# ── 阶段 ────────────────────────────────────────────────────────────────

_QUOTED = re.compile(r"\b(?:quotation|proforma|quote) (?:is |has been )?(?:attached|enclosed|sent)\b|\battached (?:is )?(?:our |the )?(?:quotation|quote|proforma)\b|报价单(?:已|见附|发)|附上报价|已发报价", re.I)
_SELECTED = re.compile(r"\b(?:NG|BG|LP|GX)-?\d{2,4}[A-Z]?\b|\b(?:i|we) (?:recommend|suggest) (?:the|our)\b|推荐(?:您|型号|使用)", re.I)


def suggest_stage(messages: list[dict], facts: dict, orders: list[dict]) -> str:
    if any(o["status"] not in ("cancelled", "pending") for o in orders):
        return "won"
    sent = "\n".join(m["content"] or "" for m in messages
                     if m["direction"] == "outbound" and m.get("status", "sent") == "sent")
    if _QUOTED.search(sent):
        return "quoted"
    if _SELECTED.search(sent) and "power" in facts:
        return "selected"
    return "qualify" if facts else "new"


def advance(current: str, suggested: str) -> str:
    """自动只往前走，也不会改动已成交或已丢单的客户。"""
    if current in ("won", "lost") or suggested == "lost":
        return current
    return suggested if _ORDER[suggested] > _ORDER[current] else current


# ── 跟进 ────────────────────────────────────────────────────────────────

# 只有客气话的回复。用词必须全部落在这张表里，多一个有内容的词都不算。
_THANKS = re.compile(
    r"^(?:(?:ok(?:ay)?|k|thanks?(?: you)?|thank u|thx|tks|ty|many|much|so|very|a lot|appreciated?|noted|got it|understood|great|"
    r"good|nice|perfect|fine|cool|alright|all right|welcome|you|too|dear|sir|bro|friend|have a (?:nice|good|great) (?:day|weekend|evening)|"
    r"will (?:check|review)|bye|gracias|obrigad[oa]|shukran|merci|"
    r"好的?|谢谢您?你?|多谢|感谢|收到|明白了?|了解|知道了|嗯|哦|辛苦了?|不客气|没问题|再见)[\s,.!~，。！、～]*)+$", re.I)
_EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]+")
STALE = timedelta(days=7)          # 等回复超过这么久，就不再算今天的待办
STALE_FOLLOW = timedelta(days=21)  # 跟进过期超过这么久，同上


def _courtesy(m: dict) -> bool:
    if (m.get("message_type") or "text") != "text":
        return False
    raw = (m["content"] or "").strip()
    text = _EMOJI.sub(" ", raw).strip()
    return bool(raw) and len(text) <= 60 and (not text or bool(_THANKS.match(text)))


def no_reply_needed(live: list[dict]) -> bool:
    """客户最后只说了客气话，而且我们上一条没有问问题。问过问题时，"ok" 可能就是答应了，仍然要处理。"""
    n = len(live)
    while n and live[n - 1]["direction"] == "inbound":
        n -= 1
    return 0 < n < len(live) and not re.search(r"[?？]", live[n - 1]["content"] or "") and all(_courtesy(m) for m in live[n:])


def _waiting_since(live: list[dict]) -> str:
    """从客户这一轮的第一条算起，他再催一次不会把等待时间清零。隔了一天以上算新的一轮。"""
    n = len(live) - 1
    while n and live[n - 1]["direction"] == "inbound":
        a, b = _dt(live[n - 1]["sent_at"]), _dt(live[n]["sent_at"])
        if not a or not b or b - a > timedelta(days=1):
            break
        n -= 1
    return live[n]["sent_at"]


def follow_plan(messages: list[dict], grade: str, stage: str, status: str = "active",
                now: Optional[datetime] = None, snooze: Optional[str] = None,
                stopped: Optional[str] = None) -> dict:
    """只根据聊天记录推算，重启、改级别或换人处理都不会丢失进度。"""
    now = now or datetime.now()
    live = [m for m in messages if m["direction"] == "inbound"
            or m.get("status", "sent") in ("sent", "unknown", "pending")]
    if status != "active":
        return {"state": "off", "why": "客户状态不允许联系"}
    if not live:
        return {"state": "off", "why": "还没有聊天记录"}
    last, polite = live[-1], no_reply_needed(live)
    if last["direction"] == "inbound" and not polite:
        mark = str(last.get("id") or len(live) - 1)
        if stopped == mark:
            return {"state": "off", "why": "你标记过不用回复", "cycle": mark, "can_resume": True, "marked": True}
        since = _waiting_since(live)
        at = _dt(since)
        return {"state": "reply", "since": since, "why": "客户在等你回复", "cycle": mark,
                "stale": bool(at and now - at > STALE)}
    if stage in ("won", "lost"):
        return {"state": "off", "why": f"{STAGES[stage]}，不再自动提醒"}
    cycle, start = "0", 0
    for n, m in enumerate(live):
        if m["direction"] == "inbound":
            cycle, start = str(m.get("id") or n), n + 1
    if stopped == cycle:
        return {"state": "off", "why": "你已停止这一轮跟进", "cycle": cycle, "can_resume": True}
    touches: list[datetime] = []
    for m in live[start:]:
        at = _dt(m["sent_at"])
        if at and (not touches or at - touches[-1] >= TOUCH_GAP):
            touches.append(at)
    if polite and _dt(last["sent_at"]):
        touches = [_dt(last["sent_at"])]
    gaps = CADENCE[grade]
    done = len(touches) - 1
    if not touches or done >= len(gaps):
        why = "D 级客户不安排跟进" if not gaps else f"已跟进 {done} 次没有回音，先停下"
        return {"state": "off", "why": why, "cycle": cycle, "done": max(done, 0)}
    due = touches[-1] + timedelta(days=gaps[done])
    until = _dt(snooze)
    if until and until > due:
        due = until
    return {"state": "due" if due <= now else "scheduled", "due": due.isoformat(timespec="minutes"),
            "step": done + 1, "total": len(gaps), "cycle": cycle, "stale": now - due > STALE_FOLLOW,
            "why": f"客户说了谢谢，还没有下文，第 {done + 1} 次跟进（共 {len(gaps)} 次）" if polite else f"客户没有回复，第 {done + 1} 次跟进（共 {len(gaps)} 次）"}


_ASK = {"power": ("需要的功率（kW）", "the power you need (kW)"),
        "fuel": ("气源类型", "the gas type (natural gas, biogas or LPG)"),
        "electrical": ("电压和频率", "the voltage and frequency"),
        "duty": ("连续运行还是备用", "whether it runs continuously or as standby")}
_FUEL_EN = {"沼气": "biogas", "填埋气": "landfill gas", "伴生气": "associated gas", "天然气": "natural gas",
            "燃气": "gas", "LPG": "LPG", "LNG / CNG": "LNG/CNG"}


def follow_draft(messages: list[dict], result: dict, stage: str, step: int, name: str = "") -> str:
    """按客户说过的需求写草稿。不写价格、不承诺交期。"""
    facts, missing = result["facts"], result["missing"]
    last_in = next((m["content"] for m in reversed(messages) if m["direction"] == "inbound"), "")
    cn = bool(re.search("[一-龥]", last_in or ""))
    first = (name or "").split()[0] if name and not re.fullmatch(r"[\d+\s-]+", name) else ""
    power, fuel = facts.get("power", {}).get("value", ""), facts.get("fuel", {}).get("value", "")
    if cn:
        what = " ".join(x for x in (power, fuel) if x)
        topic = f"您之前问的 {what} 机组" if what else "您之前咨询的机组"
        ask = f"方便告诉我{_ASK[missing[0]][0]}吗？" if missing else "技术条件已经齐了，还有哪里需要我确认吗？"
        if stage == "quoted":
            ask = "报价您看过了吗？有需要调整的地方可以直接告诉我。"
        if step >= 3:
            return f"您好，{topic}现在还在考虑吗？如果计划有变化也没关系，回我一句就行，我好安排。"
        return f"您好，跟进一下{topic}。{ask}"
    what = " ".join(x for x in (power, _FUEL_EN.get(fuel, fuel)) if x)
    topic = f"your {what} genset enquiry" if what else "your generator enquiry"
    hi = f"Hi {first}, " if first else "Hello, "
    if step >= 3:
        return f"{hi}is {topic} still active? If the plan has changed, no problem. A short reply helps me know how to support you."
    if stage == "quoted":
        return f"{hi}following up on {topic}. Have you had a chance to review the quotation? Happy to adjust anything that doesn't fit."
    if missing:
        return f"{hi}following up on {topic}. Could you confirm {_ASK[missing[0]][1]}? Then I can check the right model for you."
    return f"{hi}following up on {topic}. I have the main technical details. Is there anything else you would like me to check?"
