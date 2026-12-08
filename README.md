# WhatsApp AI Business Bot

[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Async%20API-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![OpenAI Compatible](https://img.shields.io/badge/LLM-OpenAI%20%2F%20DeepSeek%20%2F%20Claude-412991)](https://platform.openai.com/)
[![Node.js](https://img.shields.io/badge/Node.js-WhatsApp%20Bridge-339933?logo=nodedotjs&logoColor=white)](https://nodejs.org/)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](https://www.docker.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

> 面向出海 ToB 业务场景的 **WhatsApp AI 智能客服、多格式资料问答与自动化跟进系统**（支持多租户、人工接管与连发消息合并）。
> An AI-powered WhatsApp business assistant built with **Python (FastAPI) + Node.js Bridge (Baileys) + OpenAI-compatible LLMs + APScheduler + Docker**, featuring multi-tenant isolation, human takeover, message batching, multi-format document parsing, and reliable scheduled follow-ups.

---

## 核心功能 (Key Features)

- **AI 智能回复与上下文管理**：兼容 OpenAI / DeepSeek / Claude 等 OpenAI 协议接口，支持多轮上下文窗口管理、静默时段控制与每小时/每日限流防骚扰。
- **人工接管与防抖合批（Human-in-the-loop & Message Batching）**：
  - **人工接管**：销售在手机或其他已登录设备亲自回复客户后，AI 对该客户自动暂停 `business.human_takeover_minutes` 分钟（默认 120 分钟），期间不自动回复、不主动跟进；管理台也支持一键「人工接管 2 小时」或「恢复 AI」。
  - **连发消息合并**：客户在短时间内连续发送多条碎片消息时，Bridge 自动防抖聚合（默认 6 秒、最长 20 秒，可通过 `MESSAGE_BATCH_MS` / `MESSAGE_BATCH_MAX_MS` 调整），让 AI 一次性完整理解并回复。
  - **富媒体占位与兜底**：收到图片、语音、文件等非文本消息时自动记入占位并标记「需人工查看」，避免 AI 盲目幻觉回复。
- **多格式企业文档解析**：内置 PDF / Word / Excel / CSV / TXT 文档提取（可选 OCR 支持扫描件），将产品规格书直接转化为 AI 回复参考上下文。
- **自动化定时跟进与可靠发送**：基于 `APScheduler` 实现客户跟进任务定时触发、发送队列管理与异常重试，支持无副作用的隔离测试模式（`--no-scheduler`）。
- **双进程解耦与多租户安全**：Python FastAPI 负责核心业务、Webhook 鉴权、AI 编排与 Web 管理台，Node.js Bridge 负责 WhatsApp 消息通道与离线守护监控。
- **工程化交付**：提供 `Dockerfile` / `docker-compose.yml` 一键容器化部署、Cloudflare Tunnel 安全接入参考及 Python + Node 自动化回归测试与 GitHub Actions CI。

---

## 系统架构 (Architecture)

```mermaid
flowchart LR
    WA["WhatsApp Client"] <--> Bridge["Node.js WhatsApp Bridge\n(bridge/ · Batching & Watchdog)"]
    Bridge <--> API["FastAPI Backend\n(src/api_server.py & admin_api.py)"]
    UI["Web Admin Console\n(src/static/admin.html)"] <--> API
    API --> Router["Message Router & Human Takeover\n(src/message_router.py)"]
    Router --> LLM["OpenAI-Compatible LLM\n(OpenAI / DeepSeek / Claude)"]
    API --> Docs["Document Parser\n(PDF / Word / Excel / OCR)"]
    API --> Sched["APScheduler Follow-up Engine\n(src/scheduler.py & send_service.py)"]
    API --> DB[("SQLite Database\n(src/database.py)")]
```

---

## 界面预览 (Web Console Preview)

| 总览仪表盘 (Dashboard) | 客户会话管理 (Conversations) | 产品资料库 (Product Docs) |
| :---: | :---: | :---: |
| ![Dashboard](docs/screenshots/dashboard.png) | ![Conversations](docs/screenshots/conversations.png) | ![Product Docs](docs/screenshots/product-docs.png) |

---

## 快速开始 (Quick Start)

### 方式一：Docker Compose 一键部署（推荐）

需要 Python 3.10+、Node 20+。

```bash
git clone https://github.com/Grant-dex/WhatsApp_bot.git
cd WhatsApp_bot
cp .env.example .env   # 填入你的 LLM API Key
docker compose up -d --build
```

启动后访问：`http://127.0.0.1:8000`（默认仅监听本机回环地址，公网访问建议配合 Cloudflare Tunnel + Access，参考 `deploy/cloudflared-config.example.yml` 与 `docs/DEPLOY.md`）。

### 方式二：本地开发运行

```bash
# 1. 初始化 Python 虚拟环境与依赖
./run_web.sh --setup

# 2. 启动 Web 管理控制台
./run_web.sh

# （可选）同时启动 Node.js WhatsApp Bridge
npm --prefix bridge install
./run_web.sh --with-bridge
```

常用启动参数：
- `./run_web.sh --port 8080`：指定端口
- `./run_web.sh --no-scheduler`：仅运行控制台，不触发自动跟进调度（适合本地测试）
- `.venv/bin/pip install -r requirements-ocr.txt`：安装可选扫描版 PDF/图片 OCR 依赖

---

## 项目结构 (Project Structure)

```text
WhatsApp_bot/
├── src/
│   ├── web_main.py         # Web 服务启动入口
│   ├── api_server.py       # 核心业务与 Webhook 回调 FastAPI 服务
│   ├── admin_api.py        # 管理台后端 API
│   ├── message_router.py   # 消息路由、人工接管与状态控制
│   ├── database.py         # SQLite 数据持久化层
│   ├── send_service.py     # 可靠发送与限流服务
│   ├── scheduler.py        # APScheduler 定时跟进调度
│   └── static/             # Web 管理控制台前端资源
├── bridge/                 # Node.js WhatsApp 协议桥接模块（含合批与守护）
├── deploy/                 # Cloudflare Tunnel 部署配置模板
├── docs/                   # 部署文档与界面截图
├── tests/                  # Python & Node 自动化测试套件
├── config.yaml             # 业务限流、人工接管、模型与调度配置
├── Dockerfile
└── docker-compose.yml
```

---

## 自动化测试 (Tests)

```bash
# Python 单元测试与回归测试
PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -v

# Node.js Bridge 语法与测试检查
node --check bridge/index.js
node --test bridge/test/*.test.js tests/js/*.test.js
```

---

## License

MIT License. See [LICENSE](LICENSE) for details.
