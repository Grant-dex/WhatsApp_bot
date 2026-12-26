"""V12–V14 的接口。权限在 auth 中间件里按路径统一判断（见 team.allowed）。"""
from __future__ import annotations

import asyncio
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

import accounts
import backup
import crm
import crm_service
import llm_meter
import media
import ops
import presales_desk
import team
import tenancy
from config import get_config, get_data_dir

router = APIRouter(prefix="/admin/api")


async def _call(fn, *args, **kwargs):
    """业务规则不通过时返回能看懂的中文提示。"""
    try:
        result = await asyncio.to_thread(fn, *args, **kwargs)
    except LookupError as exc:
        return JSONResponse({"error": str(exc.args[0]) if exc.args else "没有找到"}, status_code=404)
    except (ValueError, FileNotFoundError) as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return result if result is not None else {"ok": True}


def _owner_id() -> str:
    tenant = tenancy.current()
    if not tenant:
        raise ValueError("请先登录")
    return tenant.user_id


def _has_key() -> bool:
    from config import get_api_key
    try:
        return bool(get_api_key())
    except RuntimeError:
        return False


def _tenant_dir() -> Path:
    # 数据库在 <目录>/data/customers.db。以数据库的实际位置为准。
    return Path(get_config().database.path).resolve().parent.parent


# ── 自己的账号 ──────────────────────────────────────────────────────────

class NewPassword(BaseModel):
    current: str = Field(max_length=200)
    new: str = Field(max_length=200)


def _my_session(request: Request) -> str:
    return request.cookies.get(accounts.SESSION_COOKIE) or ""


@router.post("/account/password")
async def change_password(data: NewPassword, request: Request):
    import auth
    me = team.current()
    key = (auth._client_ip(request), "password:" + me.email)
    if auth._check_rate_limit(key):
        return JSONResponse({"error": "输错次数过多，请几分钟后再试"}, status_code=429)
    if not await asyncio.to_thread(accounts.authenticate, me.email, data.current):
        auth._record_failure(key)
        return JSONResponse({"error": "现在的密码不对"}, status_code=400)
    try:
        await asyncio.to_thread(accounts.update_password, me.email, data.new)  # 同时退出所有设备
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    auth._clear_failures(key)
    token = await asyncio.to_thread(accounts.create_session, me.user_id, auth._client_ip(request), request.headers.get("user-agent", ""))
    response = JSONResponse({"ok": True})
    auth._set_session_cookie(response, token, request)
    return response


@router.get("/account/sessions")
async def my_sessions(request: Request):
    return {"items": await asyncio.to_thread(accounts.list_sessions, team.current().user_id, _my_session(request))}


@router.post("/account/sign-out-others")
async def sign_out_others(request: Request):
    return {"ok": True, "count": await asyncio.to_thread(accounts.revoke_other_sessions, team.current().user_id, _my_session(request))}


@router.get("/ops/access")
async def access():
    """其他设备能不能打开、用哪个地址打开。"""
    return await asyncio.to_thread(ops.access)


# ── 启动信息 ────────────────────────────────────────────────────────────

_bridge_cache: dict[str, tuple[float, dict]] = {}


async def _bridge() -> dict:
    """顶部状态灯每次刷新都会用到，缓存几秒，避免拖慢页面。"""
    from admin_api import _get_bridge_status
    tenant = tenancy.current()
    key = tenant.user_id if tenant else "default"
    hit = _bridge_cache.get(key)
    if hit and time.monotonic() - hit[0] < 5:
        return hit[1]
    status = await _get_bridge_status()
    value = {"online": status["online"], "authenticated": status["authenticated"], "phone": status.get("phone")}
    _bridge_cache[key] = (time.monotonic(), value)
    return value


@router.get("/crm/me")
async def me():
    from bot_state import is_paused, is_proactive_followups_enabled
    actor = team.current()
    bridge = await _bridge()
    return {"email": actor.email, "role": actor.role, "role_label": team.ROLES[actor.role],
            "bridge": {"connected": bridge["online"] and bridge["authenticated"], "online": bridge["online"]},
            "demo": os.getenv("WA_DEMO") == "1", "has_key": await asyncio.to_thread(_has_key), "paused": await asyncio.to_thread(is_paused),
            "agent": await asyncio.to_thread(presales_desk.brief),
            "auto_follow": await asyncio.to_thread(is_proactive_followups_enabled),
            "grades": {k: v[0] for k, v in crm.GRADES.items()}, "stages": crm.STAGES, "facts": crm.FACT_LABELS}


# ── V12 CRM ─────────────────────────────────────────────────────────────

@router.get("/crm/desk")
async def desk(v: str = ""):
    return await _call(crm_service.desk, v)


@router.get("/crm/overview")
async def overview():
    return await _call(crm_service.overview)


@router.get("/crm/board")
async def board():
    return await _call(crm_service.board)


@router.get("/crm/customers/{cid}")
async def customer(cid: int, limit: int = Query(200, ge=1, le=5000)):
    return await _call(_customer, cid, limit)


def _customer(cid: int, limit: int) -> dict:
    data = crm_service.detail(cid, limit)
    if not data:
        raise LookupError("客户不存在或已删除")
    data["agent"] = presales_desk.suggestion(cid)
    # 售前助手知道选了哪个型号，它的跟进话术比通用模板更具体
    if data["agent"] and data["agent"]["follow"] and data["plan"]["state"] == "due" and data["plan"].get("step") == 1:
        data["plan"]["draft"] = data["agent"]["follow"]
    return data


class NewCustomer(BaseModel):
    name: str = Field(max_length=80)
    phone: str = Field(max_length=40)
    company: str = Field(default="", max_length=120)
    notes: str = Field(default="", max_length=1000)


@router.post("/crm/customers")
async def add_customer(data: NewCustomer):
    result = await _call(crm_service.create_customer, data.name, data.phone, data.company, data.notes)
    return {"ok": True, "id": result} if isinstance(result, int) else result


class StageChange(BaseModel):
    stage: str
    reason: str = Field(default="", max_length=200)


@router.post("/crm/customers/{cid}/stage")
async def change_stage(cid: int, data: StageChange):
    return await _call(crm_service.set_stage, cid, data.stage, team.current().email, data.reason)


class GradeChange(BaseModel):
    grade: Optional[Literal["A", "B", "C", "D"]] = None
    reason: str = Field(default="", max_length=200)


@router.post("/crm/customers/{cid}/grade")
async def change_grade(cid: int, data: GradeChange):
    return await _call(crm_service.set_grade, cid, data.grade, data.reason)


class FollowChange(BaseModel):
    action: Literal["snooze", "stop", "resume"]
    days: int = 1


@router.post("/crm/customers/{cid}/follow")
async def change_follow(cid: int, data: FollowChange):
    return await _call(crm_service.set_follow, cid, data.action, data.days)


class OwnerChange(BaseModel):
    email: Optional[str] = Field(default=None, max_length=200)


@router.post("/crm/customers/{cid}/owner")
async def change_owner(cid: int, data: OwnerChange):
    def apply():
        if data.email and tenancy.current():
            if data.email not in {m["email"] for m in team.members(_owner_id()) if m["active"]}:
                raise ValueError("团队里没有这个人")
        crm_service.set_owner(cid, data.email)
    return await _call(apply)


@router.get("/crm/people")
async def people():
    """分配客户时用的下拉名单，只含邮箱。"""
    if not tenancy.current():
        return {"items": []}
    rows = await asyncio.to_thread(team.members, _owner_id())
    return {"items": [m["email"] for m in rows if m["active"]]}


# ── V13 运营 ────────────────────────────────────────────────────────────

@router.get("/crm/alerts")
async def alert_list():
    bridge = await _bridge()

    def collect():
        files = backup.listing(_tenant_dir())
        items = ops.alerts(bridge, backup_at=files[0]["at"] if files else "")
        if team.current().role not in ("owner", "admin"):
            items = [a for a in items if a["go"] == "desk" or a["key"] == "bridge"]
        return {"items": items}
    return await _call(collect)


@router.get("/ops/summary")
async def ops_summary():
    def collect():
        import json
        baseline = json.loads(ops.BASELINE.read_text(encoding="utf-8")) if ops.BASELINE.is_file() else None
        return {"costs": ops.costs(), "evals": ops.eval_history(), "baseline": baseline,
                "agreement": crm_service.agreement(), "backups": backup.listing(_tenant_dir())[:5],
                "model": get_config().ai.model, "base_url": get_config().ai.base_url}
    return await _call(collect)


@router.post("/ops/eval")
async def run_eval():
    return await _call(ops.evaluate_and_save)


@router.post("/ops/budget")
async def save_budget(data: dict):
    return await _call(llm_meter.save_settings, data)


@router.post("/ops/backup")
async def make_backup():
    def go():
        out = backup.run(_tenant_dir(), Path(get_config().database.path))
        return {"ok": True, "name": out.name, **backup.verify(out)}
    return await _call(go)


@router.get("/ops/backup/{name}")
async def download_backup(name: str):
    path = _tenant_dir() / "backups" / name
    if not re.fullmatch(r"backup-[\d-]+\.zip", name) or not path.is_file():
        return JSONResponse({"error": "没有这份备份"}, status_code=404)
    return FileResponse(path, filename=name, media_type="application/zip")


class ModelChange(BaseModel):
    model: str = Field(min_length=1, max_length=80, pattern=r"^[\w./:-]+$")
    base_url: str = Field(min_length=8, max_length=200)


@router.post("/ops/model")
async def save_model(data: ModelChange):
    def apply():
        url = data.base_url.strip().rstrip("/")
        if not re.fullmatch(r"https://[\w.:/-]+|http://(?:127\.0\.0\.1|localhost)(?::\d+)?[\w./-]*", url):
            raise ValueError("接口地址要以 https:// 开头，本机模型可用 http://127.0.0.1")
        folder = get_data_dir()
        env = folder / ".env"
        lines = env.read_text(encoding="utf-8").splitlines() if env.exists() else []
        lines = [x for x in lines if not x.strip().startswith(("LLM_MODEL=", "LLM_BASE_URL="))]
        env.write_text("\n".join(lines + [f"LLM_MODEL={data.model}", f"LLM_BASE_URL={url}"]) + "\n", encoding="utf-8")
        tenancy.invalidate_env(folder)
        from config import reload_current_config
        reload_current_config()
    return await _call(apply)


@router.post("/ops/test")
async def test_model():
    def test_connection():
        from ai_reply import _get_client
        start = time.monotonic()
        try:
            client = _get_client().with_options(timeout=15, max_retries=0)
            client.chat.completions.create(model=get_config().ai.model, max_tokens=5,
                                           messages=[{"role": "user", "content": "Reply OK"}])
        except Exception as exc:
            code = getattr(exc, "status_code", None)
            tip = {401: "API Key 不对", 402: "账户余额不足", 403: "没有权限使用这个模型", 404: "模型名称或接口地址不对",
                   400: "模型名称可能不对", 429: "请求太频繁或额度用完"}.get(code)
            if isinstance(exc, llm_meter.BudgetExceeded):
                tip = "今天的 AI 预算已用完"
            elif isinstance(exc, RuntimeError):
                tip = "还没有填写 API Key"
            raise ValueError(tip or f"连不上模型服务（{type(exc).__name__}）")
        return {"ok": True, "ms": int((time.monotonic() - start) * 1000)}
    return await _call(test_connection)


# ── V14 团队 ────────────────────────────────────────────────────────────

@router.get("/team/members")
async def team_members():
    return {"items": await asyncio.to_thread(team.members, _owner_id()), "roles": team.ROLES}


class Invite(BaseModel):
    role: Literal["admin", "sales", "viewer"]


@router.post("/team/invite")
async def team_invite(data: Invite, request: Request):
    item = await _call(team.invite, _owner_id(), data.role)
    return {"path": "/join#" + item["token"], "expires_at": item["expires_at"]} if isinstance(item, dict) else item


class MemberChange(BaseModel):
    role: Optional[Literal["admin", "sales", "viewer"]] = None
    remove: bool = False


@router.post("/team/members/{uid}")
async def change_member(uid: str, data: MemberChange):
    return await _call(team.update_member, _owner_id(), uid, role=data.role, remove=data.remove)


@router.get("/audit")
async def audit_log():
    return {"items": await asyncio.to_thread(team.audit_rows)}


# ── 售前助手（V9–V11） ──────────────────────────────────────────────────

@router.get("/assistant")
async def assistant():
    return await _call(presales_desk.status)


class AssistantSwitch(BaseModel):
    assistant: Optional[bool] = None
    flash: Optional[bool] = None


@router.post("/assistant/switch")
async def assistant_switch(data: AssistantSwitch):
    return await _call(presales_desk.switch, data.assistant, data.flash)


@router.post("/assistant/mcp-test")
async def assistant_mcp_test():
    try:
        return await presales_desk.mcp_test()
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


@router.post("/assistant/{kind}")
async def assistant_files(kind: Literal["catalog", "guides"], files: list[UploadFile] = File(...)):
    from admin_api import _read_limited
    if len(files) > 20:
        return JSONResponse({"error": "一次最多上传 20 个文件"}, status_code=400)
    items = []
    for f in files:
        content = await _read_limited(f, presales_desk.LIMIT)
        if content is None:
            return JSONResponse({"error": f"“{f.filename}”超过 20 MB"}, status_code=400)
        items.append((f.filename or "", content))
    return await _call(presales_desk.install, kind, items)


@router.get("/crm/media/{conversation_id}")
async def media_file(conversation_id: int):
    try:
        path, mime, name, inline = await asyncio.to_thread(media.find, conversation_id)
    except LookupError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    response = FileResponse(path, media_type=mime, filename=name,
                            content_disposition_type="inline" if inline else "attachment")
    response.headers["Cache-Control"] = "private, max-age=3600"
    if mime != "application/pdf":  # Chrome 自带的 PDF 阅读器在这条限制下打不开
        response.headers["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; media-src 'self'; style-src 'unsafe-inline'"
    return response


@router.post("/crm/customers/{cid}/file")
async def send_customer_file(cid: int, file: UploadFile = File(...), caption: str = Form(default="", max_length=900)):
    from send_service import send_manual_file
    row = await asyncio.to_thread(lambda: crm_service.db().execute("SELECT phone FROM customers WHERE id=?", (cid,)).fetchone())
    if not row:
        return JSONResponse({"error": "没有找到这位客户"}, status_code=404)
    data = await file.read(media.MAX_SEND + 1)
    try:
        item = await asyncio.to_thread(media.store, data, file.filename or "")
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    result = await send_manual_file(cid, row["phone"], item, data, caption.strip())
    if result["status"] == "unknown":
        result["error"] = "不确定有没有发出去。请先在手机上看一眼，确认没有发出再重发"
    elif not result["ok"]:
        offline = any(w in str(result["error"]) for w in ("unreachable", "认证", "connect"))
        result["error"] = "WhatsApp 没有连上，文件没有发出去。连接好以后再发" if offline else f"文件没有发出去：{result['error']}"
    return result


class DemoMessage(BaseModel):
    cid: int
    text: str = Field(min_length=1, max_length=600)


@router.post("/crm/demo/inbound")
async def demo_inbound(data: DemoMessage):
    """只在演示模式下可用：假装客户发来一条消息。"""
    if os.getenv("WA_DEMO") != "1":
        return JSONResponse({"error": "只有演示模式可以模拟客户来信"}, status_code=404)
    from database import get_connection, save_message
    row = get_connection().execute("SELECT phone FROM customers WHERE id=?", (data.cid,)).fetchone()
    if not row or not data.text.strip():
        return JSONResponse({"error": "没有找到这位客户"}, status_code=404)
    if not presales_desk.brief()["on"]:
        await asyncio.to_thread(save_message, data.cid, "inbound", data.text.strip(), status="received", send_kind="inbound")
        return {"ok": True}
    import secrets
    from gas_tasks import tick
    from message_router import handle_incoming_message
    await handle_incoming_message(row["phone"], data.text.strip(), "DEMO-IN-" + secrets.token_hex(8))
    await asyncio.to_thread(tick)
    return {"ok": True}
