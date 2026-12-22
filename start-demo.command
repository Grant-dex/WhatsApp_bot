#!/bin/bash
# 一键体验 V14。第一次运行会安装依赖，之后几秒就能打开。
cd "$(dirname "$0")" || exit 1
PY=""
for c in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$c" >/dev/null && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then PY="$c"; break; fi
done
if [ -z "$PY" ]; then echo "需要 Python 3.10 或更新的版本，请到 python.org 下载安装"; exit 1; fi
[ -d .venv-demo ] || "$PY" -m venv .venv-demo || exit 1
if [ ! -f .venv-demo/ready ]; then
  echo "第一次运行，正在安装依赖…"
  .venv-demo/bin/python -m pip install -q -r requirements.txt && touch .venv-demo/ready || { echo "安装失败，请检查网络后重试"; exit 1; }
fi
# 本机有 V8–V11 用过的向量模型时，把售前助手也装上
if [ ! -f .venv-demo/agent-ready ] && .venv-demo/bin/python -c 'import sys; sys.exit(sys.version_info < (3, 12))'; then
  MODEL=$(.venv-demo/bin/python scripts/demo_v14.py --find-model "$@")
  if [ -n "$MODEL" ]; then
    echo "找到本地向量模型，正在安装售前助手的组件…"
    .venv-demo/bin/python -m pip install -q -r requirements-gas-v7.txt && touch .venv-demo/agent-ready || echo "这一步没装成功，先打开其他功能"
  fi
fi
exec .venv-demo/bin/python scripts/demo_v14.py "$@"
