"""V13 · 运营：自动评测、告警、成本统计。"""
from __future__ import annotations

import json
import os
import socket
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import crm
import crm_service
import llm_meter
from database import db_write
from v14_schema import db

ROOT = Path(__file__).resolve().parent.parent
DATASET = ROOT / "evals" / "grading.jsonl"
BASELINE = ROOT / "evals" / "baseline.json"
# 低于这条线就算没通过。取首次盲测成绩 22/24 往下留一题的余量。
MIN_ACCURACY = 0.87
_CLOCK = datetime(2026, 12, 22, 12)  # 固定时钟，评测结果不随运行日期变化


# ── 自动评测 ────────────────────────────────────────────────────────────

def load_cases(path: Path = DATASET) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def as_messages(case: dict, now: datetime = _CLOCK) -> list[dict]:
    return [{"id": n, "direction": m["dir"], "content": m["text"], "status": "received" if m["dir"] == "inbound" else "sent",
             "sent_at": (now - timedelta(hours=m["hours_ago"])).isoformat()} for n, m in enumerate(case["messages"], 1)]


def run_grading(cases: Optional[list[dict]] = None) -> dict:
    cases = load_cases() if cases is None else cases
    report = {"rules": crm.RULES, "splits": {}, "misses": []}
    for split in ("dev", "holdout"):
        mine = [c for c in cases if c["split"] == split]
        right = worth = tp = fp = fn = 0
        for c in mine:
            r = crm.evaluate(as_messages(c), c.get("company", ""), _CLOCK)
            right += r["grade"] == c["grade"]
            worth += (r["grade"] in "AB") == (c["grade"] in "AB")
            want, got = set(c["facts"]), set(r["facts"])
            tp, fp, fn = tp + len(want & got), fp + len(got - want), fn + len(want - got)
            if r["grade"] != c["grade"]:
                report["misses"].append({"id": c["id"], "split": split, "want": c["grade"], "got": r["grade"],
                                         "score": r["score"], "text": [m["text"] for m in c["messages"] if m["dir"] == "inbound"][-1]})
        report["splits"][split] = {"total": len(mine), "right": right, "accuracy": right / len(mine) if mine else 0,
                                   "worth_right": worth,
                                   "fact_precision": tp / (tp + fp) if tp + fp else 1, "fact_recall": tp / (tp + fn) if tp + fn else 1}
    report["passed"] = all(s["accuracy"] >= MIN_ACCURACY for s in report["splits"].values())
    return report


def evaluate_and_save() -> dict:
    report = run_grading()
    now = datetime.now().isoformat(timespec="seconds")
    db()
    with db_write() as w:
        w.execute("INSERT INTO eval_runs(at,suite,passed,report) VALUES(?,?,?,?)",
                  (now, "grading", int(report["passed"]), json.dumps(report, ensure_ascii=False)))
        w.execute("DELETE FROM eval_runs WHERE id NOT IN (SELECT id FROM eval_runs ORDER BY id DESC LIMIT 60)")
    return {"at": now, **report}


def eval_history(limit: int = 14) -> list[dict]:
    return [{"at": r["at"], "passed": bool(r["passed"]), **json.loads(r["report"])} for r in db().execute(
        "SELECT * FROM eval_runs WHERE suite='grading' ORDER BY id DESC LIMIT ?", (limit,))]


# ── 成本 ────────────────────────────────────────────────────────────────

def costs(days: int = 14) -> dict:
    today = datetime.now().date()
    since = (today - timedelta(days=days - 1)).isoformat()
    conn = db()
    by_day = {r["d"]: dict(r) for r in conn.execute(
        """SELECT substr(at,1,10) AS d, SUM(cost) AS cost, SUM(outcome='ok') AS ok, SUM(outcome='failed') AS failed,
                  SUM(outcome='blocked') AS blocked FROM llm_calls WHERE at>=? GROUP BY d""", (since,))}
    series = []
    for n in range(days):
        d = (today - timedelta(days=days - 1 - n)).isoformat()
        r = by_day.get(d, {})
        series.append({"day": d, "cost": r.get("cost") or 0, "calls": (r.get("ok") or 0) + (r.get("failed") or 0),
                       "failed": r.get("failed") or 0, "blocked": r.get("blocked") or 0})
    features = [dict(r) for r in conn.execute(
        """SELECT feature, COUNT(*) AS calls, SUM(cost) AS cost, SUM(in_tokens) AS in_tokens, SUM(out_tokens) AS out_tokens,
                  AVG(CASE WHEN outcome='ok' THEN ms END) AS ms, SUM(outcome='failed') AS failed
           FROM llm_calls WHERE at>=? AND outcome<>'blocked' GROUP BY feature ORDER BY cost DESC, calls DESC""", (since,))]
    s = llm_meter.settings()
    return {"days": series, "features": features, "today": series[-1]["cost"], "total": sum(x["cost"] for x in series),
            "settings": s}


# ── 告警 ────────────────────────────────────────────────────────────────

def alerts(bridge: Optional[dict] = None, everyone: Optional[list[dict]] = None, backup_at: Optional[str] = None,
           now: Optional[datetime] = None) -> list[dict]:
    """每条都写明发生了什么、点哪里处理。按严重程度排序。"""
    now = now or datetime.now()
    conn, found = db(), []

    def add(level, key, title, tip, go):
        found.append({"level": level, "key": key, "title": title, "tip": tip, "go": go})

    if bridge is not None and not (bridge.get("online") and bridge.get("authenticated")):
        add("high", "bridge", "WhatsApp 没有连上", "现在收不到新消息，也发不出去。去设置里重新连接。", "settings")
    everyone = crm_service.rows() if everyone is None else everyone
    late = [r for r in everyone if r["plan"]["state"] == "reply" and not r["plan"].get("stale") and r["grade"] in "AB"
            and (at := crm._dt(r["plan"]["since"])) and now - at > timedelta(hours=4)]
    if late:
        add("high", "late", f"{len(late)} 位重要客户等了超过 4 小时", "、".join(r["name"] for r in late[:3]) + (" 等" if len(late) > 3 else ""), "desk")
    old = [r for r in everyone if r["plan"]["state"] == "reply" and r["plan"].get("stale") and r["grade"] in "AB"]
    if old:
        add("mid", "shelved", f"{len(old)} 位重要客户搁置超过 7 天没有回复", "在处理台的“搁置”里，值得的回一条，不用回的标记掉。", "desk")
    wrong = conn.execute("SELECT COUNT(*) FROM gas_corrections WHERE state='pending'").fetchone()[0]
    if wrong:
        add("mid", "corrections", f"{wrong} 条资料纠错等你审核", "审核前，这些资料不会再用来回复客户。", "docs")
    day = (now - timedelta(hours=24)).isoformat()
    bad = conn.execute("SELECT SUM(status='failed') AS f, SUM(status='unknown') AS u FROM conversations "
                       "WHERE direction='outbound' AND sent_at>=? AND send_kind<>'legacy'", (day,)).fetchone()
    if bad["f"]:
        add("high", "failed", f"24 小时内有 {bad['f']} 条消息没发出去", "打开对话查看原因，再手动重发。", "desk")
    if bad["u"]:
        add("mid", "unknown", f"24 小时内有 {bad['u']} 条消息结果不明", "可能已经送达。先看手机，再决定要不要重发。", "desk")
    ai = conn.execute("SELECT COUNT(*) AS n, SUM(outcome='failed') AS f FROM llm_calls WHERE at>=? AND outcome<>'blocked'",
                      (day,)).fetchone()
    if ai["n"] >= 5 and ai["f"] / ai["n"] >= 0.2:
        add("high", "ai", f"AI 调用失败率 {ai['f'] * 100 // ai['n']}%", "检查 API Key、余额和模型名称。", "settings")
    s = llm_meter.settings()
    if s["daily_budget"] > 0:
        used = llm_meter.spent_today() / s["daily_budget"]
        if used >= 1:
            add("high", "budget", "今天的 AI 预算用完了", ("云端润色已停止，草稿改用本地话术。" if os.getenv("GAS_V8") == "1" else "AI 已停止调用，客户只会收到简单的确认回复。") if s["hard_stop"] else "仍在继续调用，请留意费用。", "ops")
        elif used >= 0.8:
            add("mid", "budget", f"今天的 AI 预算已用 {used:.0%}", "用完后会自动停止调用。" if s["hard_stop"] else "用完后不会自动停止。", "ops")
    last = conn.execute("SELECT passed FROM eval_runs WHERE suite='grading' ORDER BY id DESC LIMIT 1").fetchone()
    if last and not last["passed"]:
        add("mid", "eval", "分级评测没有通过", "最近改过规则的话，先看看哪些题答错了。", "ops")
    if backup_at is not None:
        at = crm._dt(backup_at)
        if not at or now - at > timedelta(days=7):
            add("mid", "backup", "超过 7 天没有备份" if at else "还没有做过备份", "在运营页点一下“立即备份”。", "ops")
    return sorted(found, key=lambda a: a["level"] != "high")


def access() -> dict:
    """局域网里的 iPad、手机用什么地址打开。只监听本机时返回空列表。"""
    port = os.getenv("API_PORT", "8000")
    if os.getenv("WA_LISTEN", "127.0.0.1") in ("127.0.0.1", "localhost", "::1"):
        return {"open": False, "urls": []}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))  # UDP 不会真的发包，只是问系统会用哪个网卡
            ip = s.getsockname()[0]
        except OSError:
            ip = ""
    return {"open": True, "urls": [f"http://{ip}:{port}"] if ip and not ip.startswith("127.") else []}
