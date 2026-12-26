"""V14 · 团队：同事用自己的账号登录，共用同一份客户数据。

一个租户 = 老板账号的数据目录。成员登录后，中间件把租户换成老板的，
并按角色放行。销售只能做白名单里的操作，新接口默认不开放给销售。
"""
from __future__ import annotations

import hashlib
import re
import secrets
import sqlite3
import uuid
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

import accounts

ROLES = {"owner": "负责人", "admin": "管理员", "sales": "销售", "viewer": "只读"}
INVITE_DAYS = 7

_SCHEMA = """
CREATE TABLE IF NOT EXISTS team_members (
    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role TEXT NOT NULL, added_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS team_invites (
    token_hash TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role TEXT NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL, used_by TEXT
)"""


@dataclass(frozen=True)
class Actor:
    user_id: str
    email: str
    role: str


_actor: ContextVar[Optional[Actor]] = ContextVar("wa_actor", default=None)
_ready = None


def current() -> Actor:
    # 没有登录上下文（命令行、测试）时等同负责人
    return _actor.get() or Actor("local", "本机", "owner")


def set_current(actor: Optional[Actor]):
    return _actor.set(actor)


def reset_current(token) -> None:
    _actor.reset(token)


def _conn():
    global _ready
    conn = accounts.get_conn()
    if _ready is not conn:
        with accounts._lock:
            for statement in _SCHEMA.split(";"):
                conn.execute(statement)
            conn.commit()
        _ready = conn
    return conn


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def membership(user_id: str) -> Optional[dict]:
    with accounts._lock:
        row = _conn().execute("SELECT * FROM team_members WHERE user_id=?", (user_id,)).fetchone()
    return dict(row) if row else None


def resolve(session: dict) -> tuple[dict, Actor]:
    """把登录会话换成（实际租户，操作人）。成员的租户是老板。"""
    m = membership(session["user_id"])
    if not m:
        return session, Actor(session["user_id"], session["email"], "owner")
    owner = accounts.get_user(m["owner_id"])
    if not owner or owner["status"] != "active":
        raise PermissionError("团队已停用，请联系负责人")
    return ({"user_id": owner["id"], "email": owner["email"], "data_dir": owner["data_dir"]},
            Actor(session["user_id"], session["email"], m["role"]))


def is_member(user_id: str) -> bool:
    return membership(user_id) is not None


def tenant_users() -> list[dict]:
    """只返回真正拥有数据目录的账号。定时任务按它遍历，避免成员让同一份数据跑两遍。"""
    with accounts._lock:
        ids = {r["user_id"] for r in _conn().execute("SELECT user_id FROM team_members")}
    return [u for u in accounts.list_users() if u["id"] not in ids]


def members(owner_id: str) -> list[dict]:
    owner = accounts.get_user(owner_id)
    out = [{"id": owner["id"], "email": owner["email"], "role": "owner", "since": owner["created_at"], "active": True}] if owner else []
    with accounts._lock:
        rows = _conn().execute(
            """SELECT u.id,u.email,u.status,m.role,m.added_at,(SELECT MAX(last_seen) FROM sessions WHERE user_id=u.id) AS seen
               FROM team_members m JOIN users u ON u.id=m.user_id WHERE m.owner_id=? ORDER BY m.added_at""", (owner_id,)).fetchall()
    return out + [{"id": r["id"], "email": r["email"], "role": r["role"], "since": r["added_at"],
                   "seen": r["seen"], "active": r["status"] == "active"} for r in rows]


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def invite(owner_id: str, role: str) -> dict:
    if role not in ("admin", "sales", "viewer"):
        raise ValueError("请选择管理员、销售或只读")
    token = secrets.token_urlsafe(24)
    expires = (datetime.now() + timedelta(days=INVITE_DAYS)).isoformat(timespec="seconds")
    conn = _conn()
    with accounts._lock:
        conn.execute("INSERT INTO team_invites(token_hash,owner_id,role,created_at,expires_at) VALUES(?,?,?,?,?)",
                     (_digest(token), owner_id, role, _now(), expires))
        conn.commit()
    return {"token": token, "role": role, "expires_at": expires}


def check_invite(token: str) -> Optional[dict]:
    with accounts._lock:
        row = _conn().execute("SELECT * FROM team_invites WHERE token_hash=? AND used_by IS NULL AND expires_at>?",
                              (_digest(token or ""), _now())).fetchone()
    return dict(row) if row else None


def join(token: str, email: str, password: str) -> dict:
    """用邀请链接加入。邀请只能用一次；被移除的成员可以凭新邀请重新加入。"""
    item = check_invite(token)
    if not item:
        raise ValueError("邀请链接已失效，请让负责人重新发一个")
    owner = accounts.get_user(item["owner_id"])
    existing = accounts.get_user_by_email(email)
    if existing:
        m = membership(existing["id"])
        if existing["status"] == "active" or not m or m["owner_id"] != owner["id"]:
            raise ValueError("这个邮箱已经注册过了，请换一个或直接登录")
    pwd = accounts.hash_password(password)  # 先校验密码，再占用邀请
    email = (email or "").strip().lower()
    if "@" not in email or len(email) < 5:
        raise ValueError("邮箱格式不正确")
    user_id = existing["id"] if existing else uuid.uuid4().hex
    conn = _conn()
    # 账号、成员关系和邀请在同一个事务里写入。中途失败时不会留下一个
    # 指向老板数据、却没有角色限制的账号。
    with accounts._lock:
        try:
            if not conn.execute("UPDATE team_invites SET used_by=? WHERE token_hash=? AND used_by IS NULL",
                                (user_id, item["token_hash"])).rowcount:
                raise ValueError("邀请链接已被使用")
            if existing:
                conn.execute("UPDATE users SET status='active',password_hash=? WHERE id=?", (pwd, user_id))
            else:
                conn.execute("INSERT INTO users(id,email,password_hash,data_dir,created_at,is_owner) VALUES(?,?,?,?,?,0)",
                             (user_id, email, pwd, owner["data_dir"], _now()))
            conn.execute("INSERT INTO team_members(user_id,owner_id,role,added_at) VALUES(?,?,?,?) "
                         "ON CONFLICT(user_id) DO UPDATE SET role=excluded.role,added_at=excluded.added_at",
                         (user_id, owner["id"], item["role"], _now()))
            conn.commit()
        except sqlite3.IntegrityError:
            conn.rollback()
            raise ValueError("这个邮箱已经注册过了，请换一个或直接登录")
        except Exception:
            conn.rollback()
            raise
    return accounts.get_user(user_id)


def update_member(owner_id: str, user_id: str, *, role: Optional[str] = None, remove: bool = False) -> None:
    m = membership(user_id)
    if not m or m["owner_id"] != owner_id:
        raise LookupError("团队里没有这个人")
    conn = _conn()
    with accounts._lock:
        if remove:
            # 保留成员关系并停用账号：旧密码不能再登录，操作记录仍能看出是谁
            conn.execute("UPDATE users SET status='disabled' WHERE id=?", (user_id,))
            conn.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
        else:
            if role not in ("admin", "sales", "viewer"):
                raise ValueError("请选择管理员、销售或只读")
            conn.execute("UPDATE team_members SET role=? WHERE user_id=?", (role, user_id))
        conn.commit()


# ── 权限 ────────────────────────────────────────────────────────────────

# 含密钥、登录二维码或系统日志的读取接口，只给负责人和管理员
_PRIVATE_READS = re.compile(r"/admin/api/(?:qr|proxy|netcheck|activity|bridge|setup-status|ops(?:/.*)?|audit|team/members)$")
_SALES_WRITES = re.compile(
    r"/admin/api/(?:"
    r"crm/customers(?:/\d+/(?:stage|grade|follow|owner|file))?|"
    r"customers/\d+/(?:ai-pause|status)|send-manual|"
    r"agent/(?:draft|review)/\d+/\d+|agent/workspace/\d+/\d+|agent/corrections|crm/demo/inbound|"
    r"orders(?:/\d+)?)$")
_OWNER_ONLY = re.compile(r"/admin/api/team/(?:invite|members/.*)$")


# 每个人都能管自己的密码和登录设备
_SELF = re.compile(r"/admin/api/account/(?:password|sessions|sign-out-others)$")


def allowed(role: str, method: str, path: str) -> bool:
    if not path.startswith("/admin/api/"):
        return True
    if role == "owner" or _SELF.match(path):
        return True
    read = method in ("GET", "HEAD")
    if role == "admin":
        return read or not _OWNER_ONLY.match(path)
    if read:
        return not _PRIVATE_READS.match(path)
    if role != "sales":
        return False
    return method != "DELETE" and bool(_SALES_WRITES.match(path))


# ── 操作记录 ────────────────────────────────────────────────────────────

_LABELS = [
    (r"/send-manual$", "发送消息"), (r"/crm/customers/\d+/file$", "发送文件"), (r"/crm/customers$", "新建客户"), (r"/crm/customers/\d+/stage$", "修改阶段"),
    (r"/crm/customers/\d+/grade$", "修改级别"), (r"/crm/customers/\d+/follow$", "调整跟进"),
    (r"/crm/customers/\d+/owner$", "分配客户"), (r"/customers/\d+/ai-pause$", "人工接管 / 恢复 AI"),
    (r"/customers/\d+/status$", "编辑客户"), (r"/customers/import$", "导入客户"), (r"/customers/\d+$", "删除客户"),
    (r"/customers/\d+/conversations$", "清空对话"), (r"/orders", "修改订单"), (r"/product-docs", "修改产品资料"),
    (r"/setup$", "更新 API Key"), (r"/bot-state/toggle$", "暂停 / 恢复机器人"),
    (r"/settings/proactive-followups$", "自动跟进开关"), (r"/bridge/", "WhatsApp 连接"), (r"/proxy$", "修改代理"),
    (r"/ops/budget$", "修改 AI 预算"), (r"/ops/eval$", "运行评测"), (r"/ops/backup$", "备份数据"), (r"/ops/model$", "修改模型"),
    (r"/team/invite$", "邀请同事"), (r"/team/members/", "修改团队成员"), (r"/agent/(?:draft|review|workspace)", "AI 草稿"),
    (r"/agent/corrections$", "提交资料纠错"), (r"/agent/corrections/\d+$", "审核资料纠错"),
    (r"/assistant/catalog$", "更新机型目录"), (r"/assistant/guides$", "更新售前手册"), (r"/assistant/switch$", "售前助手开关"), (r"/assistant/mcp-test$", "测试 MCP"),
    (r"/followups/", "跟进计划"), (r"/account/password$", "修改密码"), (r"/account/sign-out-others$", "退出其他设备"),
]


def label(path: str) -> str:
    return next((text for pattern, text in _LABELS if re.search(pattern, path)), "其他操作")


def audit(actor: Actor, method: str, path: str, ok: bool) -> None:
    """只记谁、什么时候、做了什么、对象编号。不记录消息正文和密钥。"""
    from database import db_write
    from v14_schema import db
    number = re.search(r"/(\d+)(?:/|$)", path)
    name = label(path) + ("（删除）" if method == "DELETE" and "删除" not in label(path) else "")
    db()
    with db_write() as w:
        w.execute("INSERT INTO audit_log(at,actor,role,action,target,ok) VALUES(?,?,?,?,?,?)",
                  (_now(), actor.email, actor.role, name, "#" + number.group(1) if number else None, int(ok)))


def audit_rows(limit: int = 100) -> list[dict]:
    from v14_schema import db
    return [dict(r) for r in db().execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,))]
