#!/bin/bash
# 用你电脑上的真模型，把 V1–V14 全部测一遍。不联网、不发消息、不碰真实数据。
D="$(cd "$(dirname "$0")" && pwd)" || exit 1
if [ ! -x "$D/.venv-demo/bin/python" ]; then echo "请先运行一次 start-demo.command，把组件装好"; exit 1; fi
exec "$D/.venv-demo/bin/python" "$D/scripts/self_check.py" "$@"
