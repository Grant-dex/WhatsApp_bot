"""V14 · 备份与恢复检查。用 SQLite 在线备份，服务运行中也能得到一致的副本。

只含数据库和配置。不含 .env（密钥）和 WhatsApp 登录状态，恢复后需重新填 Key、扫码。
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import tempfile
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

KEEP = 14


def _copy_db(source: Path, target: Path) -> None:
    src = sqlite3.connect(f"file:{source}?mode=ro", uri=True, timeout=30)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
        # 备份文件要能单独打开，不依赖 -wal
        dst.execute("PRAGMA journal_mode=DELETE")
        if dst.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise RuntimeError("备份校验没有通过")
    finally:
        dst.close()
        src.close()


def run(data_dir: Path, db_path: Optional[Path] = None, keep: int = KEEP) -> Path:
    data_dir = Path(data_dir)
    db_path = Path(db_path) if db_path else data_dir / "data" / "customers.db"
    if not db_path.is_file():
        raise FileNotFoundError(f"找不到数据库：{db_path}")
    folder = data_dir / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"backup-{datetime.now():%Y%m%d-%H%M%S-%f}.zip"
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        copy = Path(tmp) / "customers.db"
        _copy_db(db_path, copy)
        partial = Path(tmp) / "partial.zip"
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(copy, "data/customers.db")
            if (data_dir / "config.yaml").is_file():
                z.write(data_dir / "config.yaml", "config.yaml")
            for name in ("gas_v4.sqlite", "gas_guides.sqlite"):  # 机型目录和手册，写入时是整体替换，直接复制即可
                if (data_dir / name).is_file():
                    z.write(data_dir / name, name)
        os.chmod(partial, 0o600)
        os.replace(partial, out)
    for old in sorted(folder.glob("backup-*.zip"))[:-keep]:
        old.unlink()
    return out


def accounts_copy(root: Path) -> Optional[Path]:
    """登录账号和团队成员在单独的库里，也要备份，否则换电脑后要重新邀请同事。"""
    source = Path(root) / "accounts.db"
    if not source.is_file():
        return None
    folder = Path(root) / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"accounts-{datetime.now():%Y%m%d-%H%M%S}.db"
    _copy_db(source, target)
    os.chmod(target, 0o600)
    for old in sorted(folder.glob("accounts-*.db"))[:-KEEP]:
        old.unlink()
    return target


def overdue(data_dir: Path, hours: float = 20) -> bool:
    items = listing(data_dir)
    return not items or datetime.now() - datetime.fromisoformat(items[0]["at"]) > timedelta(hours=hours)


def listing(data_dir: Path) -> list[dict]:
    files = sorted((Path(data_dir) / "backups").glob("backup-*.zip"), reverse=True)
    return [{"name": f.name, "size": f.stat().st_size,
             "at": datetime.fromtimestamp(f.stat().st_mtime).isoformat(timespec="seconds")} for f in files]


def verify(archive: Path) -> dict:
    """解压到临时目录实际打开一次，确认这份备份真的能用。"""
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(archive) as z:
        target = Path(tmp) / "customers.db"
        target.write_bytes(z.read("data/customers.db"))
        conn = sqlite3.connect(target)
        try:
            ok = conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            return {"ok": ok, "customers": conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0],
                    "messages": conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]}
        finally:
            conn.close()


def main() -> int:
    ap = argparse.ArgumentParser(description="备份全部租户，或校验一份备份")
    ap.add_argument("--data-dir", default=os.getenv("WHATSAPP_BOT_DATA_DIR", "data"))
    ap.add_argument("--verify", metavar="ZIP")
    args = ap.parse_args()
    if args.verify:
        result = verify(Path(args.verify))
        print(result)
        return 0 if result["ok"] else 1
    root = Path(args.data_dir)
    folders = [root] + [p for p in sorted((root / "tenants").glob("*")) if p.is_dir()]
    failed = 0
    for folder in folders:
        if not (folder / "data" / "customers.db").is_file():
            continue
        try:
            out = run(folder)
            print("已备份", out, verify(out))
        except Exception as exc:
            failed += 1
            print("备份失败", folder, exc, file=sys.stderr)
    saved = accounts_copy(root)
    if saved:
        print("已备份账号库", saved)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
