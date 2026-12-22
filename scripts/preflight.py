#!/usr/bin/env python3
"""V14 上线前检查。只读取配置，不修改任何东西。有必须修的问题时退出码为 1。

    python scripts/preflight.py --data-dir ./data
"""
import argparse
import os
import shutil
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def check(data: Path, env=os.environ) -> list[tuple[str, str]]:
    out = []

    def add(level, text):
        out.append((level, text))

    off = env.get("WA_ALLOW_SIGNUP", "1") in ("0", "false", "no")
    if off:
        add("通过", "自助注册已关闭")
    elif env.get("WA_SIGNUP_CODE"):
        add("通过", "注册需要邀请码")
    else:
        add("必修", "任何人都能注册。请设置 WA_ALLOW_SIGNUP=0，或设置 WA_SIGNUP_CODE")
    origin = env.get("WA_PUBLIC_ORIGIN", "")
    add(*(("通过", f"公网地址 {origin}") if origin.startswith("https://") else ("必修", "请把 WA_PUBLIC_ORIGIN 设为你的 https:// 地址")))
    if env.get("WA_DEMO") == "1":
        add("必修", "演示模式还开着，请去掉 WA_DEMO")
    if not data.is_dir() or not os.access(data, os.W_OK):
        add("必修", f"数据目录不存在或不能写入：{data}")
        return out
    add("通过", "数据目录可以写入")
    free = shutil.disk_usage(data).free / 1e9
    add("通过" if free > 2 else "留意", f"硬盘剩余 {free:.1f} GB")
    accounts = data / "accounts.db"
    users = 0
    if accounts.is_file():
        db = sqlite3.connect(f"file:{accounts}?mode=ro", uri=True)
        try:
            users = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        except sqlite3.Error:
            pass
        finally:
            db.close()
    add(*(("通过", f"已有 {users} 个账号") if users else ("必修", "还没有负责人账号。第一个打开网页的人会成为负责人，请先自己创建")))
    backups = list(data.glob("backups/backup-*.zip")) + list(data.glob("tenants/*/backups/backup-*.zip"))
    add("通过" if backups else "留意", f"有 {len(backups)} 份备份" if backups else "还没有备份")
    bridge = ROOT / "bridge" / "node_modules"
    add(*(("通过", "WhatsApp 连接组件已安装") if bridge.is_dir() and shutil.which("node") else ("必修", "缺少 Node 或 bridge/node_modules，连不上 WhatsApp")))
    if env.get("GAS_V8") == "1":
        from importlib.util import find_spec
        model = Path(env.get("WHATSAPP_GAS_V5_MODEL") or "/-")
        ok = model.is_dir() and all(find_spec(n) for n in ("onnxruntime", "tokenizers", "langgraph", "mcp"))
        add(*(("通过", "售前助手的模型和组件都在") if ok else ("必修", "打开了售前助手，但缺少模型文件夹或 requirements-gas-v7.txt 里的组件，客户消息不会有草稿")))
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        add("留意", "正在用 root 运行，建议换成普通用户")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="上线前检查")
    ap.add_argument("--data-dir", default=os.getenv("WHATSAPP_BOT_DATA_DIR") or ("/data" if Path("/data").is_dir() else str(ROOT / "data")))
    rows = check(Path(ap.parse_args().data_dir))
    for level, text in rows:
        print(f"[{level}] {text}")
    bad = sum(level == "必修" for level, _ in rows)
    print(f"\n{'可以上线' if not bad else f'还有 {bad} 项必须先修'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
