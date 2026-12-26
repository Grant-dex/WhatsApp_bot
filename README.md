# WhatsApp 海外售前 Agent 与自动跟进系统

[体验 V11 售前工作台](docs/gas-v11/README.md) · 并排对比机型、核对手册和案例出处、审核资料纠错。

[体验 V10 售前工作台](docs/gas-v10/README.md) · 多语言询盘分流、现场条件核对与项目记忆。

[体验 V9 售前对话](docs/gas-v9/README.md) · 多项目切换、连续查询参数、历史建议与发送记录、离线回放。

[![Tests](https://github.com/Grant-dex/WhatsApp_bot/actions/workflows/pr-check.yml/badge.svg)](https://github.com/Grant-dex/WhatsApp_bot/actions/workflows/pr-check.yml)
[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Async%20API-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![OpenAI Compatible](https://img.shields.io/badge/LLM-OpenAI%20%2F%20DeepSeek%20%2F%20Claude-412991)](https://platform.openai.com/)
[![Node.js](https://img.shields.io/badge/Node.js-WhatsApp%20Bridge-339933?logo=nodedotjs&logoColor=white)](https://nodejs.org/)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](https://www.docker.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

> 面向出海 ToB 业务场景的 **WhatsApp AI 智能客服、多格式资料问答与自动化跟进系统**（支持多租户、人工接管与连发消息合并）。
> An AI-powered WhatsApp business assistant built with **Python (FastAPI) + Node.js Bridge (Baileys) + OpenAI-compatible LLMs + APScheduler + Docker**, featuring multi-tenant isolation, human takeover, message batching, multi-format document parsing, and reliable scheduled follow-ups.

---

## 业务背景与成果 (Background & Results)

- **场景**：面向中东、东南亚客户的出海 B2B 工业设备业务，客户在 WhatsApp 上的技术咨询多且高度重复，人工回复慢、夜间和时差时段容易漏回。
- **演进**：先用 n8n 低代码工作流验证「AI 先回、人工兜底」的流程，跑通后再演进为现在这套 Python + Node.js 系统，把可靠发送、人工接管、多租户隔离等关键环节做稳。
- **结果**：在真实业务中上线，基础咨询的首次响应从 **5–8 小时缩短到 5 分钟以内**；117 个自动化测试（Python 97 + Node.js 20）在 GitHub Actions 上持续运行。

---

## V14 · 客户处理台

![总览](docs/screenshots/v14-home.png)

![处理台](docs/screenshots/v14-desk.png)

**正式使用**（macOS / Linux，需要 Python 3.12+ 和 Node 20+）：

```bash
git clone https://github.com/Grant-dex/WhatsApp_bot.git
cd WhatsApp_bot
bash start.command
```

第一次打开时创建负责人账号，再到“设置”里扫码连接 WhatsApp。审核模式一直打开：不会自动回复客户，只有你点发送才会发出去。数据在 `~/WhatsApp-Data`，和程序分开，更新程序不影响数据。

想用同一个 Wi-Fi 下的 iPad 或手机打开，改用 `bash start-for-ipad.command`，终端和“设置”页会显示地址和二维码。这个地址没有加密，不要在公共 Wi-Fi 下用。

> WhatsApp 连接使用非官方的 Baileys，有被限制账号的风险。建议用单独的业务号码，不要群发。

**先体验**：不需要 WhatsApp 或 API Key，数据是虚构的，关掉就清空。本机有 V8–V11 用过的向量模型时，会同时打开售前助手：

```bash
bash start-demo.command
```

- **售前助手（V9–V11）**：新消息先查资料、写好草稿，附机型对比和出处，由人核对后发送。目录和手册可以在网页上更新，资料有误可以提交审核。
- **V12 CRM**：按“客户说清楚了什么、想不想买”分 A–D 级，每一分都能点回客户原话。阶段自动往前走，跟进节奏随级别变化，发送前由人确认。
- **V13 运营**：分级自动评测（合成题 24 道盲测，新规则 22/24，旧打分 6/24）、告警、AI 费用统计和每日预算。
- **V14 团队与部署**：负责人、管理员、销售、只读四种角色，邀请链接、操作记录、每晚备份和上线前检查。

```bash
bash self-check.command      # 按版本自检 V1–V14
bash connect-claude.command  # 让 Claude 桌面版通过 MCP 查机型目录
```

[设计说明、验证结果和限制](docs/v14/README.md) · [从 V11 升级](docs/v14/MERGE.md)

## V8 · 海外售前 Agent 工作台

[启动本地交互演示、查看接入说明和测试](docs/gas-v8/README.md)

客户先提出 150 kW 沼气机组需求，随后把 60 Hz 改成 50 Hz。Agent 会保留其余条件，重新选型，通过 MCP 复核参数并显示产品 Wiki 和规格出处。销售在同一个页面处理新询盘、复核草稿、查看长期项目记忆和到期跟进。V8 默认关闭，演示使用合成数据，无需连接 WhatsApp。

## V7 · 燃气发电机组售前 Agent

[查看评测结果与复跑方法](docs/gas-v7/README.md) · [对比 92 条询盘](docs/gas-v7/demo.html) · [会话与审批看板](docs/gas-v7/monitor.html)

下载仓库后用浏览器打开 `docs/gas-v7/demo.html`，展开客户问题可对比规则、Prompt A 和 Prompt B 的工具选择、草稿与引用。离线演示无需账号、密钥或 WhatsApp 连接。

V7 用 LangGraph 编排只读工具，结合规格检索、订单归属校验和一次性审批。另提供独立的 MCP 目录服务。本地 Qwen3 合成回放中，规则通过 82/92，Prompt B 配合规则通过 85/92。B 在 69 道有工具标签的题中直接选对 28 道，模型路由默认关闭。

## 人工接管后的售前 Agent（本地扩展）

**“GX-120 的额定频率是多少？我的订单发货了吗？”** 销售接管会话后点击“售前 Agent 草稿”。模型可以先检索规格书，再查当前客户的订单状态。界面把原文、状态与草稿放在一起，供销售逐项复核。未命中、模型异常及命中报价规则时交给人工。工具没有发送权限。

此扩展与原自动回复分开使用。上面的首次响应时间来自基础系统的业务使用记录。本地扩展在虚构数据与模拟模型下验证，新增测试已在本地通过，线上效果待验证。

[查看架构图、演练步骤、检索对照和回退说明](docs/AGENT_DELIVERY.md)

```bash
# 安装原有依赖后离线运行，不需配置密钥或连接 WhatsApp
python scripts/demo_presales.py
python scripts/eval_presales.py
```

## 核心功能 (Key Features)

- **AI 智能回复与上下文管理**：兼容 OpenAI / DeepSeek / Claude 等 OpenAI 协议接口，支持多轮上下文窗口管理、静默时段控制与每小时/每日限流防骚扰。
- **人工接管与防抖合批（Human-in-the-loop & Message Batching）**：
  - **人工接管**：销售在手机或其他已登录设备亲自回复客户后，AI 对该客户自动暂停 `business.human_takeover_minutes` 分钟（默认 120 分钟），期间不自动回复、不主动跟进；管理台也支持一键「人工接管 2 小时」或「恢复 AI」。
  - **连发消息合并**：客户在短时间内连续发送多条碎片消息时，Bridge 自动防抖聚合（默认 6 秒、最长 20 秒，可通过 `MESSAGE_BATCH_MS` / `MESSAGE_BATCH_MAX_MS` 调整），让 AI 一次性完整理解并回复。
  - **富媒体占位与兜底**：收到图片、语音、文件等非文本消息时自动记入占位并标记「需人工查看」，避免 AI 盲目幻觉回复。
- **Maker-Checker 双步生成**：AI 写好跟进消息后，由一个看不到原始提示词的独立审核调用按 6 项标准复查（像真人发的、语言自然、符合本次跟进目的、称呼正确、足够简短、无虚构价格和交期承诺），不合格就带着反馈重写，最多 2 次，仍不合格则改用安全的默认话术（`src/message_reviewer.py`）。
- **多格式企业文档解析**：内置 PDF / Word / Excel / CSV / TXT 文档提取（可选 OCR 支持扫描件），将产品规格书直接转化为 AI 回复参考上下文。
- **自动化定时跟进与可靠发送**：基于 `APScheduler` 定时检查到期跟进（每 5 分钟）并每日批量推送，结合静默时段与每日配额；发送结果区分 `sent / failed / unknown` 三态，只在“请求确定没发出去”时重试，避免给客户重复发消息（详见下方「可靠性设计」）。支持无副作用的隔离测试模式（`--no-scheduler`）。
- **双进程解耦与多租户安全**：Python FastAPI 负责核心业务、Webhook 鉴权、AI 编排与 Web 管理台，Node.js Bridge 负责 WhatsApp 消息通道与离线守护监控。
- **工程化交付**：提供 `Dockerfile` / `docker-compose.yml` 一键容器化部署、Cloudflare Tunnel 安全接入参考及 Python + Node 自动化回归测试与 GitHub Actions CI。

---

## 可靠性设计 (Reliability)

WhatsApp 场景里，**给客户重复发一条消息，比少发一条更糟**。所以发送链路按“宁可待确认，也不盲目重发”设计：

| 情况 | 结果 | 是否自动重试 | 配额 |
| :--- | :--- | :--- | :--- |
| Bridge 返回平台消息 ID | `sent` | — | 计入 |
| 连接都没建立（请求确定没发出） | 重试后仍失败则 `failed` | ✅ 指数退避 | 退回 |
| 4xx / Bridge 未登录 | `failed` | ❌ | 退回 |
| 超时、5xx、返回内容无法解析（可能已送达） | `unknown`（待确认） | ❌ 不重发 | 保留 |

- **原子配额预留**：发送前用 SQLite `BEGIN IMMEDIATE` 预占当天名额，并发请求也不会超额（`database.reserve_daily_quota`）。
- **任务认领**：发送前给跟进计划打“发送中”标记，定时任务和手动“立即发送”同时触发时只有一个能成功；进程崩溃留下的标记 15 分钟后自动失效（`database.claim_followup_schedule`）。
- **生成后复查**：大模型生成消息需要几秒，期间机器人可能被暂停、客户可能退订，因此真正发送前会把所有规则再检查一遍（`send_service.send_followup_now`）。
- **重启不丢任务**：APScheduler 只负责定时唤醒，每位客户的下次跟进时间存在数据库 `next_followup_at` 中。

以上行为都有对应测试，见 `tests/test_reliability.py`（例如“超时算待确认而不是失败”“同一计划不能被并发发送两次”）。

---

## 系统架构 (Architecture)

```mermaid
flowchart LR
    WA["WhatsApp Client"] <--> Bridge["Node.js WhatsApp Bridge\n(bridge/ · Batching & Watchdog)"]
    Bridge <--> API["FastAPI Backend\n(src/api_server.py & admin_api.py)"]
    UI["Web Admin Console\n(src/static/admin.html)"] <--> API
    API --> Agent["Human-requested presales draft\n(src/presales_agent.py)"]
    Agent <--> Search["Spec retrieval / RAG\n(src/spec_search.py)"]
    Agent <--> Order["Customer-scoped order status"]
    Agent <--> LLM
    API --> Router["Message Router & Human Takeover\n(src/message_router.py)"]
    Router --> LLM["OpenAI-Compatible LLM\n(OpenAI / DeepSeek / Claude)"]
    API --> Docs["Document Parser\n(PDF / Word / Excel / OCR)"]
    API --> Sched["APScheduler Follow-up Engine\n(src/scheduler.py & send_service.py)"]
    API --> DB[("SQLite Database\n(src/database.py)")]
```

---

## 界面预览 (Web Console Preview)

> 截图使用虚构的演示数据（`tests/ui/seed_showcase.py`），由 `tests/ui/capture_showcase.py` 生成。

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
│   ├── presales_agent.py   # 受限工具调用与人工审核
│   ├── spec_search.py      # 当前租户规格分块与引用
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
