#!/bin/bash
# 让 Claude 桌面版能查机型目录（只读）。取消连接：bash connect-claude.command --remove
D="$(cd "$(dirname "$0")" && pwd)" || exit 1
if [ ! -x "$D/.venv-demo/bin/python" ]; then echo "请先运行一次 start-demo.command，把组件装好"; exit 1; fi
exec "$D/.venv-demo/bin/python" "$D/scripts/connect_claude.py" "$@"
