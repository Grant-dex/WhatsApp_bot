#!/usr/bin/env python3
"""把机型目录接到 Claude 桌面版（MCP，只读）。

    python scripts/connect_claude.py                       连接演示目录
    python scripts/connect_claude.py --index 路径/gas_v4.sqlite   连接你自己的目录
    python scripts/connect_claude.py --remove              取消连接

只在 Claude 的配置文件里增加或删除 gas-catalog 这一项，其他设置不变，改之前会备份。
"""
import argparse
import asyncio
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "src")]
NAME = "gas-catalog"


def config_path() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/Claude/claude_desktop_config.json"
    if os.name == "nt":
        return Path(os.environ["APPDATA"]) / "Claude/claude_desktop_config.json"
    return Path.home() / ".config/Claude/claude_desktop_config.json"


def update(path: Path, entry) -> bool:
    """entry 为 None 时删除。返回是否有改动。"""
    data = {}
    if path.is_file() and path.read_text(encoding="utf-8").strip():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            raise SystemExit(f"Claude 的配置文件格式有误，为了安全没有改动：{path}")
        if not isinstance(data, dict) or not isinstance(data.get("mcpServers", {}), dict):
            raise SystemExit(f"Claude 的配置文件和预期不同，为了安全没有改动：{path}")
    servers = dict(data.get("mcpServers", {}))
    if servers.get(NAME) == entry:
        return False
    if entry is None:
        servers.pop(NAME)
    else:
        servers[NAME] = entry
    data["mcpServers"] = servers
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        backup = path.with_name(f"{path.stem}.backup-{datetime.now():%Y%m%d-%H%M%S}.json")
        shutil.copy2(path, backup)
        print(f"原配置已备份：{backup.name}")
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".claude-config-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)
    return True


async def probe(entry: dict) -> int:
    """用写进配置的同一条命令启动一次，确认真的能查。"""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    env = {k: os.environ[k] for k in ("PYTHONPATH",) if k in os.environ}
    with open(os.devnull, "w") as quiet:
        async with stdio_client(StdioServerParameters(command=entry["command"], args=entry["args"], env=env), errlog=quiet) as (r, w):
            async with ClientSession(r, w) as client:
                await client.initialize()
                reply = await client.call_tool("list_models", {})
                if reply.isError:
                    raise RuntimeError("list_models")
                return json.loads(reply.content[0].text)["count"]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--index", type=Path, help="机型目录 gas_v4.sqlite。不填时用仓库自带的虚构目录")
    ap.add_argument("--model", type=Path, help="本地向量模型文件夹。不填时自动查找")
    ap.add_argument("--config", type=Path, help="Claude 配置文件的位置，一般不用填")
    ap.add_argument("--remove", action="store_true", help="取消连接")
    args = ap.parse_args()
    path = args.config or config_path()
    if args.remove:
        print("已取消连接。重新打开 Claude 后生效。" if update(path, None) else "本来就没有连接，没有改动。")
        return 0
    from demo_v14 import agent_ready, find_model
    model = args.model or find_model()
    if not model:
        print("没有找到本地向量模型。请加上 --model 文件夹路径", file=sys.stderr)
        return 1
    if not agent_ready():
        print("还没装 MCP 组件。请先运行一次 start-demo.command", file=sys.stderr)
        return 1
    index = args.index
    if index is None:
        index = ROOT / "mcp-demo" / "gas_v4.sqlite"
        from gas_rag import build
        build([ROOT / "tests/fixtures/gas_v4/DemoSpec.pdf"], index, model)
    if not index.is_file():
        print(f"找不到机型目录：{index}", file=sys.stderr)
        return 1
    # 路径全部写成绝对路径，Claude 启动时的当前目录不固定。不解析 python 的软链接，否则会离开虚拟环境
    entry = {"command": os.path.abspath(sys.executable),
             "args": [str(ROOT / "scripts/gas_mcp.py"), "--index", str(index.resolve()), "--model", str(Path(model).resolve())]}
    try:
        count = asyncio.run(asyncio.wait_for(probe(entry), 60))
    except Exception as exc:
        print(f"目录服务没有启动成功（{type(exc).__name__}），Claude 的配置没有改动", file=sys.stderr)
        return 1
    changed = update(path, entry)
    print(f"\n{'已连接' if changed else '之前已经连好，没有改动'}：{count} 个型号{'（虚构的演示目录）' if args.index is None else ''}")
    print("接下来：完全退出 Claude（Command + Q），重新打开，然后问它：\n  用 gas-catalog 查一下，150 kW 沼气、连续运行、60 Hz 选哪个型号？")
    if sys.platform == "darwin" and any(p in ROOT.parts for p in ("Downloads", "Desktop", "Documents")):
        print("\n如果 macOS 问 Claude 能不能访问这个文件夹，请点“允许”。")
    print("以后移动或删除这个程序文件夹，需要重新运行一次。取消连接请加 --remove。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
