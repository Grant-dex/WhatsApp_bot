"""V14 · 把 V9–V11 售前助手接进处理台：状态、单个客户的建议、机型目录和手册的网页导入。

判断和检索都由 gas_* 模块完成，这里不改它们的规则，也没有发送能力。
"""
from __future__ import annotations

import json
import os
import shlex
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timedelta
from importlib.util import find_spec
from pathlib import Path

import tenancy
from config import get_data_dir

CATALOG, GUIDES = "gas_v4.sqlite", "gas_guides.sqlite"
VERSIONS = ("GAS_V9", "GAS_V10", "GAS_V11")
LIMIT = 20 * 1024 * 1024


def _env() -> dict:
    tenant = tenancy.current()
    return tenancy.load_tenant_env(tenant.data_dir) if tenant else os.environ


def review_only() -> bool:
    return os.getenv("GAS_V8") == "1"


def _model() -> Path | None:
    raw = os.getenv("WHATSAPP_GAS_V5_MODEL")
    return Path(raw) if raw and Path(raw).is_dir() else None


def _read(name: str, sql: str) -> list:
    path = get_data_dir() / name
    if not path.is_file():
        return []
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            return db.execute(sql).fetchall()
    except sqlite3.Error:
        return []


def brief() -> dict:
    """每次刷新都会用到，只做很便宜的判断。on 表示草稿会自动准备好。"""
    env = _env()
    on = review_only() and _model() is not None and (get_data_dir() / CATALOG).is_file()
    return {"review_only": review_only(), "on": on, "v11": on and all(env.get(k) == "1" for k in VERSIONS)}


def status() -> dict:
    env = _env()
    missing = [n for n in ("onnxruntime", "tokenizers", "langgraph", "mcp") if find_spec(n) is None]
    guides = _read(GUIDES, "SELECT file,topic,lang,title,body FROM notes ORDER BY file,section")
    models = [json.loads(r["page"]) for r in _read(CATALOG, "SELECT page FROM wiki ORDER BY code")]
    path = get_data_dir() / CATALOG
    return {**brief(), "packages": missing, "model": _model() is not None, "versions": {k[4:].lower(): env.get(k) == "1" for k in VERSIONS},
            "flash": env.get("GAS_V8_FLASH") == "1", "models": models, "guides": [dict(r) for r in guides], "mcp": mcp_status(),
            "updated": datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds") if path.is_file() else None}


def suggestion(cid: int) -> dict | None:
    """这位客户最新一条消息的处理建议。没有开启售前助手时返回 None。"""
    if not brief()["on"]:
        return None
    import gas_tasks
    from database import customer_ai_paused, get_connection
    data = gas_tasks.workspace(cid)
    if not data["enabled"] or not data["rows"]:
        return None
    r, v = data["rows"][0], data["rows"][0]["result"]
    keep = ("draft", "advice", "suggestion", "reason", "intent", "stage", "site", "next_step", "queue", "comparison",
            "sources", "wiki", "events", "writer", "strategy", "flash_error", "v11", "action")
    follow = None
    if r["state"] in ("scheduled", "due") and v.get("draft") and (v.get("action") == "clarify" or v.get("context", {}).get("model")):
        follow = gas_tasks.follow_text(v)
    row = get_connection().execute("SELECT ai_paused_until FROM customers WHERE id=?", (cid,)).fetchone()
    return {"mid": r["mid"], "latest": r["latest"], "trace": r["trace"], "state": r["state"], "project": r["project"],
            "memory": {k: f["value"] for k, f in (r["memory"] or {}).items()}, "follow": follow,
            "held": r["state"] == "queued" and (data["paused"] or customer_ai_paused(dict(row))),
            "result": {k: v[k] for k in keep if v.get(k)}}


def draft_states() -> dict[int, tuple[int, str]]:
    from database import get_connection
    if not brief()["on"]:
        return {}
    return {r["customer_id"]: (r["mid"], r["state"]) for r in get_connection().execute("SELECT customer_id,mid,state FROM gas_tasks")}


TOOLS = {"select_set": "初筛型号", "lookup_spec": "查询参数", "list_models": "列出全部型号"}


def mcp_status() -> dict:
    """本地 MCP 目录服务的使用情况。数字来自 V6 的执行记录，不含客户内容。"""
    from database import get_connection
    calls, last = 0, None
    since = (datetime.now() - timedelta(hours=24)).timestamp()
    for r in get_connection().execute("SELECT started,steps FROM gas_runs WHERE steps LIKE '%mcp_%' ORDER BY started DESC LIMIT 500"):
        used = [s for s in json.loads(r["steps"]) if s["tool"].startswith("mcp_")]
        if used and not last:
            s = used[-1]
            last = {"tool": TOOLS.get(s["tool"][4:], s["tool"][4:]), "ok": s["ok"], "ms": round(s["ms"]),
                    "at": datetime.fromtimestamp(r["started"]).isoformat(timespec="seconds")}
        if r["started"] >= since:
            calls += len(used)
    out = {"tools": TOOLS, "calls": calls, "last": last, "ready": brief()["on"]}
    import team
    if team.current().role in ("owner", "admin"):  # 带完整路径，在哪个文件夹里打开终端都能用
        out["command"] = "bash " + shlex.quote(str(Path(__file__).resolve().parents[1] / "connect-claude.command"))
        if os.getenv("WA_DEMO") != "1":
            out["command"] += " --index " + shlex.quote(str((get_data_dir() / CATALOG).resolve()))
    return out


async def mcp_test() -> dict:
    """真的启动一次 MCP 服务，列出工具并各调用一次。"""
    import asyncio
    import time
    model, index = _model(), get_data_dir() / CATALOG
    if not model or not index.is_file():
        raise ValueError("还缺向量模型或机型目录，MCP 服务没有东西可查")
    from gas_v8 import catalog, rpc

    async def run():
        async with catalog(index, model) as client:
            names = [t.name for t in (await client.list_tools()).tools]
            listing = await rpc(client, "list_models", {})
            code = listing["models"][0]["model"]
            spec = await rpc(client, "lookup_spec", {"model": code, "field": "voltage"})
            return names, listing["count"], code, spec
    start = time.monotonic()
    try:
        names, count, code, spec = await asyncio.wait_for(run(), 40)
    except Exception as exc:
        raise ValueError("MCP 服务没有启动成功。请确认已安装 requirements-gas-v7.txt，并重新上传机型目录") from exc
    if spec.get("action") != "answer":
        raise ValueError(f"MCP 服务能启动，但没查到 {code} 的电压，请检查机型目录")
    return {"tools": [TOOLS.get(n, n) for n in names], "models": count, "sample": f"{code} 电压 {spec['sources'][0]['text'].split(': ', 1)[1]}",
            "ms": round((time.monotonic() - start) * 1000)}


def switch(assistant: bool | None = None, flash: bool | None = None) -> None:
    """按租户打开 V9–V11 和云端润色。只改这几个键，其他设置原样保留。"""
    changes = {}
    if assistant is not None:
        changes.update({k: "1" if assistant else "0" for k in VERSIONS})
    if flash is not None:
        changes["GAS_V8_FLASH"] = "1" if flash else "0"
    if not changes:
        return
    path = get_data_dir() / ".env"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    lines = [x for x in lines if x.partition("=")[0].strip() not in changes] + [f"{k}={v}" for k, v in changes.items()]
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".env-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, path)
    tenancy.invalidate_env(get_data_dir())
    if tenancy.current() is None:
        os.environ.update(changes)


def install(kind: str, files: list[tuple[str, bytes]]) -> dict:
    """用上传的文件整体替换目录或手册。全部校验通过才替换，失败时旧的继续可用。"""
    model = _model()
    if not model:
        raise ValueError("还没有配置本地向量模型，暂时不能导入")
    allowed = (".pdf", ".xlsx") if kind == "catalog" else (".md",)
    if not files:
        raise ValueError("请选择文件")
    with tempfile.TemporaryDirectory() as tmp:
        paths = []
        for name, content in files:
            name = Path(name.replace("\\", "/")).name
            if Path(name).suffix.lower() not in allowed:
                raise ValueError(f"“{name}”的格式不支持，请上传 {' 或 '.join(allowed)}")
            if len(content) > LIMIT:
                raise ValueError(f"“{name}”超过 20 MB")
            path = Path(tmp) / name
            if path.exists():
                raise ValueError(f"有两个同名文件：{name}")
            path.write_bytes(content)
            paths.append(path)
        try:
            if kind == "catalog":
                from gas_rag import build
                n = build(paths, get_data_dir() / CATALOG, model) // 6
            else:
                from gas_knowledge import build
                n = build(paths, get_data_dir() / GUIDES, model)
        except Exception as exc:
            raise ValueError(_plain(kind, exc)) from exc
    return {"ok": True, "count": n}


def _plain(kind: str, exc: Exception) -> str:
    text = str(exc)
    if kind == "guides":
        return "手册格式不对。每一节要以“## 主题 | 语言 | 标题”开头，正文不超过 800 字。旧手册没有变化。"
    for key, cn in (("duplicate model", "同一个型号出现了两次"), ("Duplicate", "同一页里有重复的参数"), ("missing unit", "有参数缺少单位，或者数值不对"),
                    ("Invalid model", "有型号写法不对，应类似 NG-210"), ("Invalid Fuel", "气源只能写天然气、沼气或液化石油气"),
                    ("Invalid Duty", "工况只能写连续或备用"), ("column", "表头要正好是：型号、燃料、额定功率、工况、频率、电压、干重"),
                    ("catalog fields", "每个型号都要写全：型号、燃料、额定功率、工况、频率、电压、干重")):
        if key in text:
            return cn + "。旧目录没有变化。"
    return "文件没有读懂，请检查格式。旧目录没有变化。"
