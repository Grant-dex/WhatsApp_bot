#!/bin/bash
# 正式使用：连接你自己的 WhatsApp，数据长期保存，关掉再开都在。
# 审核模式一直打开：不会自动回复、不会自动跟进，只有你点发送才会发出去。
# 数据在 ~/WhatsApp-Data，和程序分开，换新版本不受影响。想换位置：bash start.command --data-dir 文件夹
cd "$(dirname "$0")" || exit 1
PORT=8000; DATA="${WHATSAPP_BOT_DATA_DIR:-$HOME/WhatsApp-Data}"; EXTRA=(); LAN=""
while [ $# -gt 0 ]; do
  case "$1" in
    --data-dir) DATA="$2"; shift 2 ;;
    --port) PORT="$2"; shift 2 ;;
    --ipad) LAN=1; EXTRA+=(--host 0.0.0.0); shift ;;
    *) EXTRA+=("$1"); shift ;;
  esac
done

PY=""
for c in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$c" >/dev/null && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then PY="$c"; break; fi
done
if [ -z "$PY" ]; then echo "需要 Python 3.10 或更新的版本，请到 python.org 下载安装"; exit 1; fi
if ! command -v node >/dev/null || ! node -e 'process.exit(+process.versions.node.split(".")[0] < 20 ? 1 : 0)'; then
  echo "连接 WhatsApp 需要 Node 20 或更新的版本，请到 nodejs.org 下载安装，然后重新运行"; exit 1
fi

if [ -n "$LAN" ] && [ ! -f "$DATA/accounts.db" ]; then
  echo "请先双击 start.command，在这台电脑上创建管理员账号，再用这个方式打开。"
  echo "不然同一个 Wi-Fi 里的其他人可能抢先创建。"; exit 1
fi

# 和演示共用一套组件，装过就不用再装
[ -d .venv-demo ] || "$PY" -m venv .venv-demo || exit 1
REQ=$(cksum < requirements.txt)
if [ "$(cat .venv-demo/ready 2>/dev/null)" != "$REQ" ]; then
  FIRST=1; [ -f .venv-demo/ready ] && FIRST=""
  echo "正在安装组件，请稍等…"
  if .venv-demo/bin/python -m pip install -q -r requirements.txt; then echo "$REQ" > .venv-demo/ready
  elif [ -n "$FIRST" ]; then echo "安装失败，请检查网络后重试"; exit 1
  else echo "新组件没装成功，先用旧的打开。联网后重新启动会再试一次"; fi
fi
if [ ! -f bridge/node_modules/.ready ]; then
  echo "正在安装 WhatsApp 连接组件，只需要一次…"
  npm --prefix bridge ci --no-audit --no-fund --loglevel=error && touch bridge/node_modules/.ready || { echo "安装失败，请检查网络后重试"; exit 1; }
fi

export GAS_V8=1 GAS_V7_PROMPT=off GAS_V8_MODEL_PLAN=0 WA_ALLOW_SIGNUP=0 LANGSMITH_TRACING=false LANGCHAIN_TRACING_V2=false
unset WA_DEMO WHATSAPP_GAS_V5_MODEL
MODEL=$(.venv-demo/bin/python scripts/demo_v14.py --find-model)
if [ -n "$MODEL" ] && [ ! -f .venv-demo/agent-ready ] && .venv-demo/bin/python -c 'import sys; sys.exit(sys.version_info < (3, 12))'; then
  echo "正在安装售前助手的组件…"
  .venv-demo/bin/python -m pip install -q -r requirements-gas-v7.txt && touch .venv-demo/agent-ready || echo "这一步没装成功，先打开其他功能"
fi
if [ -n "$MODEL" ] && [ -f .venv-demo/agent-ready ]; then
  export WHATSAPP_GAS_V5_MODEL="$MODEL"
else
  echo "售前助手没有打开（缺少本地向量模型或组件），其他功能不受影响"
fi

echo
echo "数据保存在：$DATA"
echo "网页地址：http://127.0.0.1:$PORT"
if [ -n "$LAN" ]; then
  IP=$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || hostname -I 2>/dev/null | awk '{print $1}')
  echo "iPad 或手机：http://${IP:-这台电脑的局域网地址}:$PORT"
  echo "两台设备要连同一个 Wi-Fi。只在家里或公司的 Wi-Fi 下用，不要在公共 Wi-Fi 下打开。"
  echo "Mac 如果问“是否允许接入网络连接”，点“允许”。"
fi
echo "用的时候别关这个窗口。按 Ctrl+C 关闭，数据会保留。"
echo
RUN=(.venv-demo/bin/python src/web_main.py --port "$PORT" --data-dir "$DATA" ${EXTRA[@]+"${EXTRA[@]}"})
# 运行期间不让 Mac 自动睡眠，否则收不到消息
command -v caffeinate >/dev/null && exec caffeinate -i "${RUN[@]}"
exec "${RUN[@]}"
