"""V13 · 给大模型客户端套一层：记录用量和费用，超出预算时停止调用。

所有调用都经过 ai_reply._get_client()，所以只在那里包一次。
只记录数量，不保存提示词和客户内容。
"""
from __future__ import annotations

import json
import logging
import sys
import time
from datetime import datetime

logger = logging.getLogger(__name__)

# 单价为每百万 token 的美元价格。默认取 DeepSeek 官网 2026-12 deepseek-flash 的高峰价，
# 所以是偏高的估算；换模型后请在“运营”页改成实际单价。
DEFAULTS = {"daily_budget": 1.0, "hard_stop": True, "price_in": 0.30, "price_cached": 0.006, "price_out": 1.20}
KEY = "ops_budget"

_FEATURES = {"generate_reply": "自动回复", "generate_followup": "写跟进消息", "_call_ai_extraction": "提取客户信息",
             "_step": "回复草稿", "next_step": "Agent 规划", "test_connection": "连接测试"}
_MODULES = {"message_reviewer": "发送前审核", "gas_v7": "Agent 规划", "gas_v8": "Agent 规划",
            "memory_engine": "提取客户信息", "presales_agent": "回复草稿", "ai_reply": "其他生成"}


class BudgetExceeded(RuntimeError):
    pass


def settings() -> dict:
    from database import get_bot_state
    raw = get_bot_state(KEY)
    try:
        saved = json.loads(raw) if raw else {}
    except ValueError:
        saved = {}
    return {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS}}


def save_settings(data: dict) -> dict:
    from database import set_bot_state
    new = settings()
    for k in DEFAULTS:
        if k not in data:
            continue
        if k == "hard_stop":
            new[k] = bool(data[k])
            continue
        try:
            value = float(data[k])
        except (TypeError, ValueError):
            raise ValueError("预算和单价请填数字")
        if not 0 <= value <= 10000:
            raise ValueError("预算和单价要在 0 到 10000 之间")
        new[k] = value
    set_bot_state(KEY, json.dumps(new))
    return new


def spent_today() -> float:
    from v14_schema import db
    day = datetime.now().date().isoformat()
    return db().execute("SELECT COALESCE(SUM(cost),0) FROM llm_calls WHERE at>=?", (day,)).fetchone()[0]


def _feature() -> str:
    frame = sys._getframe(2)
    while frame:
        name = frame.f_code.co_name
        if name in _FEATURES:
            return _FEATURES[name]
        module = frame.f_globals.get("__name__", "")
        if module in _MODULES:
            return _MODULES[module]
        frame = frame.f_back
    return "其他"


def _record(feature, model, usage, ms, outcome, error=None) -> None:
    try:
        from database import db_write
        from v14_schema import db
        s = settings()
        tin = int(getattr(usage, "prompt_tokens", 0) or 0)
        tout = int(getattr(usage, "completion_tokens", 0) or 0)
        details = getattr(usage, "prompt_tokens_details", None)
        cached = getattr(details, "cached_tokens", None) or getattr(usage, "prompt_cache_hit_tokens", None) or 0
        cached = min(int(cached), tin)
        cost = ((tin - cached) * s["price_in"] + cached * s["price_cached"] + tout * s["price_out"]) / 1e6
        db()
        with db_write() as w:
            w.execute("INSERT INTO llm_calls(at,feature,model,in_tokens,cached_tokens,out_tokens,ms,outcome,error,cost)"
                      " VALUES(?,?,?,?,?,?,?,?,?,?)",
                      (datetime.now().isoformat(timespec="seconds"), feature, str(model)[:80], tin, cached, tout,
                       int(ms), outcome, error, cost))
    except Exception:
        # 记账失败不能影响客户收到回复
        logger.warning("记录大模型用量失败", exc_info=True)


class _Completions:
    def __init__(self, inner):
        self._inner = inner

    def create(self, *args, **kwargs):
        feature, model = _feature(), kwargs.get("model", "")
        guard(feature, model)
        start = time.monotonic()
        try:
            response = self._inner.create(*args, **kwargs)
        except Exception as exc:
            _record(feature, model, None, (time.monotonic() - start) * 1000, "failed", type(exc).__name__)
            raise
        _record(feature, model, getattr(response, "usage", None), (time.monotonic() - start) * 1000, "ok")
        return response

    def __getattr__(self, name):
        return getattr(self._inner, name)


class _Chat:
    def __init__(self, inner):
        self._inner = inner
        self.completions = _Completions(inner.completions)

    def __getattr__(self, name):
        return getattr(self._inner, name)


class _Client:
    def __init__(self, inner):
        self._inner = inner
        self.chat = _Chat(inner.chat)

    def with_options(self, **kwargs):
        return _Client(self._inner.with_options(**kwargs))

    def __getattr__(self, name):
        return getattr(self._inner, name)


def guard(feature: str, model: str) -> None:
    """给不经过 OpenAI 客户端的调用用：超出每日预算时抛出 BudgetExceeded。"""
    s = settings()
    if s["hard_stop"] and s["daily_budget"] > 0 and spent_today() >= s["daily_budget"]:
        _record(feature, model, None, 0, "blocked", "超出每日预算")
        raise BudgetExceeded("今天的 AI 预算已用完")


def note(feature: str, model: str, usage: dict | None, started: float, error: str | None = None) -> None:
    from types import SimpleNamespace
    _record(feature, model, SimpleNamespace(**(usage or {})), (time.monotonic() - started) * 1000, "failed" if error else "ok", error)


def metered(client):
    return _Client(client)
