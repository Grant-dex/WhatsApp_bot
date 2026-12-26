"""聊天里的图片、语音、视频和文件。

文件放在 <数据目录>/data/media，名字是随机的，和客户给的文件名无关。
客户发来的内容不可信：只有图片、音视频和 PDF 会在页面里直接打开，其余一律作为下载。
"""
from __future__ import annotations

import logging
import re
import secrets
import time
from pathlib import Path
from typing import Iterable, Optional

from config import get_config
from v14_schema import db

logger = logging.getLogger(__name__)

MAX_SEND = 20 * 1024 * 1024
_NAME = re.compile(r"^[0-9a-f]{32}(?:\.[a-z0-9]{1,5})?$")
_INLINE = {"image/jpeg", "image/png", "image/webp", "image/gif", "application/pdf",
           "audio/ogg", "audio/mpeg", "audio/mp4", "audio/aac", "audio/wav", "video/mp4"}
# 可以发给客户的类型。不含程序和网页文件，免得误发或被当成病毒
SENDABLE = {
    "pdf": "application/pdf", "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp",
    "doc": "application/msword", "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xls": "application/vnd.ms-excel", "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "ppt": "application/vnd.ms-powerpoint", "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "csv": "text/csv", "txt": "text/plain", "zip": "application/zip", "dwg": "image/vnd.dwg", "mp4": "video/mp4",
}
_MAGIC = {"pdf": b"%PDF", "png": b"\x89PNG", "jpg": b"\xff\xd8", "jpeg": b"\xff\xd8", "webp": b"RIFF"}


def folder() -> Path:
    return Path(get_config().database.path).resolve().parent / "media"


def _path(name: str) -> Optional[Path]:
    """只认自己起的文件名，不能借它读到别的地方。"""
    if not _NAME.match(name or ""):
        return None
    path = folder() / name
    return path if path.is_file() and not path.is_symlink() else None


def clean_name(name: str, fallback: str = "文件") -> str:
    name = re.sub(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069/\\:*?\"<>|]+", " ", str(name or "")).strip(" .")
    return name[-120:] or fallback


def record(conversation_id: int, item: dict) -> None:
    """把一条消息和它的文件连起来。没下载成功的也记一笔，页面好说明原因。"""
    db()
    from database import db_write
    file = str(item.get("file") or "")
    if file and not _path(file):
        logger.warning("忽略不认识的媒体文件名")
        file = ""
    mime = str(item.get("mime") or "application/octet-stream").split(";")[0].strip().lower()[:100]
    with db_write() as w:
        w.execute("INSERT OR REPLACE INTO message_media(conversation_id,file,mime,name,size,error) VALUES(?,?,?,?,?,?)",
                  (conversation_id, file or None, mime, clean_name(item.get("name"), ""), int(item.get("size") or 0),
                   None if file else str(item.get("error") or "failed")[:40]))


def attach(messages: Iterable[dict]) -> None:
    """给消息列表补上文件信息，不含服务器上的文件名。"""
    rows = {m["id"]: m for m in messages}
    if not rows:
        return
    ids = list(rows)
    for start in range(0, len(ids), 500):
        part = ids[start:start + 500]
        for r in db().execute(f"SELECT * FROM message_media WHERE conversation_id IN ({','.join('?' * len(part))})", part):
            rows[r["conversation_id"]]["media"] = {
                "ok": bool(r["file"]), "mime": r["mime"], "name": r["name"], "size": r["size"], "error": r["error"],
                "inline": r["mime"] in _INLINE}


def find(conversation_id: int) -> tuple[Path, str, str, bool]:
    row = db().execute("SELECT * FROM message_media WHERE conversation_id=?", (conversation_id,)).fetchone()
    path = _path(row["file"]) if row and row["file"] else None
    if not path:
        raise LookupError("这个文件已经不在了，请在手机上查看")
    inline = row["mime"] in _INLINE
    return path, row["mime"] if inline else "application/octet-stream", row["name"] or path.name, inline


def store(data: bytes, filename: str) -> dict:
    """保存要发给客户的文件，返回它的信息。"""
    name = clean_name(filename)
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in SENDABLE:
        raise ValueError("这种文件不能发。可以发 PDF、图片、Word、Excel、PPT、CSV、TXT、ZIP、DWG 和 MP4")
    if not data:
        raise ValueError("这个文件是空的")
    if len(data) > MAX_SEND:
        raise ValueError("文件超过 20 MB，请压缩后再发")
    if ext in _MAGIC and not data.startswith(_MAGIC[ext]):
        raise ValueError("文件内容和后缀对不上，可能已经损坏")
    folder().mkdir(parents=True, exist_ok=True)
    file = f"{secrets.token_hex(16)}.{ext}"
    (folder() / file).write_bytes(data)
    (folder() / file).chmod(0o600)
    return {"file": file, "mime": SENDABLE[ext], "name": name, "size": len(data)}


def sweep(older_than: float = 600) -> int:
    """清掉没有消息在用的文件（例如客户被删除之后）。刚下载、还没登记的先留着。"""
    root = folder()
    if not root.is_dir():
        return 0
    used = {r[0] for r in db().execute("SELECT file FROM message_media WHERE file IS NOT NULL")}
    gone = 0
    for path in root.iterdir():
        if _NAME.match(path.name) and path.name not in used and time.time() - path.stat().st_mtime > older_than:
            path.unlink(missing_ok=True)
            gone += 1
    return gone
