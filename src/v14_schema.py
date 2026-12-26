"""V12–V14 新增的表。全部独立于 database.py，合并到其他分支时只需带上这个文件。"""
import sqlite3
import threading

import database
from config import get_config
from database import get_connection

SCHEMA = """
CREATE TABLE IF NOT EXISTS crm_profile (
    customer_id INTEGER PRIMARY KEY REFERENCES customers(id) ON DELETE CASCADE,
    stage TEXT NOT NULL DEFAULT 'new',
    stage_by TEXT NOT NULL DEFAULT 'auto',
    stage_at TEXT,
    grade_manual TEXT,
    grade_reason TEXT,
    owner_email TEXT,
    snooze_until TEXT,
    follow_stop TEXT,
    calc_key TEXT,
    calc TEXT
);
CREATE TABLE IF NOT EXISTS crm_stage_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    from_stage TEXT, to_stage TEXT NOT NULL, actor TEXT NOT NULL, reason TEXT,
    at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_crm_stage_log ON crm_stage_log(customer_id, id);
CREATE TABLE IF NOT EXISTS llm_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL, feature TEXT NOT NULL, model TEXT NOT NULL,
    in_tokens INTEGER NOT NULL DEFAULT 0, cached_tokens INTEGER NOT NULL DEFAULT 0,
    out_tokens INTEGER NOT NULL DEFAULT 0, ms INTEGER NOT NULL DEFAULT 0,
    outcome TEXT NOT NULL, error TEXT, cost REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_llm_calls_at ON llm_calls(at);
CREATE TABLE IF NOT EXISTS eval_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL, suite TEXT NOT NULL, passed INTEGER NOT NULL, report TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL, actor TEXT NOT NULL, role TEXT NOT NULL,
    action TEXT NOT NULL, target TEXT, ok INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_audit_at ON audit_log(at);
CREATE TABLE IF NOT EXISTS message_media (
    conversation_id INTEGER PRIMARY KEY REFERENCES conversations(id) ON DELETE CASCADE,
    file TEXT, mime TEXT NOT NULL, name TEXT NOT NULL DEFAULT '', size INTEGER NOT NULL DEFAULT 0, error TEXT
);
"""

_lock = threading.Lock()
_ready: "set[tuple[int, str]]" = set()


def db() -> sqlite3.Connection:
    """当前租户的连接，首次使用时补建 V12–V14 的表。"""
    conn = get_connection()
    key = (database._epoch, get_config().database.path)
    if key not in _ready:
        with _lock:
            if key not in _ready:
                with database.db_write() as w:
                    for statement in SCHEMA.split(";"):
                        if statement.strip():
                            w.execute(statement)
                _ready.add(key)
    return conn
