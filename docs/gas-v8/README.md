# V8 · WhatsApp 海外售前 Agent 工作台

在一条客户任务里处理询盘、核对资料、审批草稿、记录需求和安排跟进。首轮使用虚构的机组目录和订单，不需要 WhatsApp、API Key 或公网部署。

## 体验一次改型

在新建的 Python 3.13 虚拟环境中，从仓库根目录执行。编码器与 V7 共用，已有模型可直接传入对应目录。

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-gas-v7.txt
export GAS_TEST_MODEL="$HOME/.cache/whatsapp-gas/minilm"
mkdir -p "$GAS_TEST_MODEL"
base=https://huggingface.co/Xenova/paraphrase-multilingual-MiniLM-L12-v2/resolve/2c4055b12046f11709e9df2c122e59ffbdc2f900
curl -fsSL "$base/tokenizer.json" -o "$GAS_TEST_MODEL/tokenizer.json"
curl -fsSL "$base/onnx/model_quantized.onnx" -o "$GAS_TEST_MODEL/model_quantized.onnx"
python scripts/demo_gas_v8.py --model "$GAS_TEST_MODEL"
```

打开 [本机工作台](http://127.0.0.1:18808)。该入口仅在本机进程运行期间可用，停止进程会清理临时数据库。

先看 Sam 的 1 MW 询盘。演示目录单机最大为 400 kW，回复先比较单机与并联方案，再问气源和用途。点「补充工况」后点「提问」，可查看无匹配时的人工复核提示。下方输入框模拟客户来信，回车提问，Shift + Enter 换行。此前问答仅在本页保留最近五轮，刷新后以数据库中的最新任务为准。

1. 选择 Mali，查看 150 kW 沼气、连续、60 Hz 的初筛建议。Agent 通过 MCP 复核 BG-180，再追加电压查询，点击「项目资料」查看已知需求、同气源机型、来源及执行记录。
2. 点击“批准并模拟发送”，再点“模拟 48 小时未回复”，可查看或取消跟进。超时后可点击“重新生成”。
3. 提交“项目改成 50 Hz，其他不变”。检查候选型号变为 BG-320，电压引用更新到第 8 页。批准模拟发送后，输入“那它的电压呢？我的订单发货了吗？”。
4. 输入“请给我最终报价”会转人工。输入“新项目，只知道气源是天然气”会重置原来的条件。
5. 选择 Ana，在销售尚未回复时提交“Continuous, 50 Hz”，系统会沿用前一轮客户给的功率和气源。

## 实际行为

|位置|工作方式|
|---|---|
|[收件入口](../../src/message_router.py#L69) 与 [调度](../../src/scheduler.py#L151)|V8 模式下新文本进入租户队列。无需先暂停机器人。每次调度最多处理 5 位客户，暂停和人工接管会抑制后台生成，销售仍可手动处理。|
|[规划循环](../../src/gas_v8.py#L154)|本地规则和检索先确定需求及候选证据。LangGraph 按剩余任务规划、调用、验证，选择下一步。MCP 初筛通过后再按返回型号核对电压。异常最多重试一次，证据不符或超预算转人工。|
|[长期记忆](../../src/gas_project.py#L23)|按租户和客户独立持久化一组当前项目条件及来源轮次。只有明确识别并通过校验的功率、气源、工况、频率进入长期状态。每轮保留审批前的快照。未说明替换的冲突保留旧值。候选型号和代词指向只在已发送的短期上下文中恢复。|
|[跟进](../../src/gas_tasks.py#L76)|选型和追问草稿经批准，且下一条人工消息与草稿完全一致并确认发送后，按 48 小时生成一次待审跟进。停用主动跟进、静默时段或暂停会延后。新消息、未确认的投递或改写会阻止旧任务继续。人工采纳只填入收件箱，发送仍需人工操作。|
|[知识页](../../src/gas_wiki.py#L7)|建库时从审核过的目录生成型号页、同气源链接、原文件摘要和页码，与检索索引一起替换。旧索引可继续查询，重建后才有 Wiki。产品资料与客户记忆分开存储。|

工作台保留每位客户的最新任务，最多展示最近 150 个活跃客户任务，历史评测可在原看板查阅。每位客户一次仅维护一个当前项目。重置条件不会删除聊天记录。自动跟进只生成待审内容，没有开放无人值守外发。

### Wiki 与 RAG 的分工

[Karpathy 的 LLM Wiki 提案](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f) 将多份资料提前整合成互相引用的页面。[小样本预注册比较](https://arxiv.org/abs/2605.18490)发现跨文档综合与单事实查询的表现有差别，结果受问题和评审方法影响。该研究没有评测本项目。

本版使用结构化目录编译产品 Wiki，没有让模型自动改写知识库。对比关联机型时查 Wiki，确认参数时核对原始检索证据，订单状态按当前客户实时查询。没有进行 Wiki 与 RAG 的业务效果 A/B 测试。

## 接入现有后台

在隔离实例上安装 V7 依赖，给每个租户准备经核准的资料，不要将演示目录用作真实选型依据。用以下命令重建目录，替换路径为对应租户自己的目录。启用前备份旧索引。

```sh
python scripts/gas_v4.py --model "$GAS_TEST_MODEL" --index "$TENANT_DIR/gas_v4.sqlite" --build "$CATALOG_FILE"
export WHATSAPP_GAS_V5_MODEL="$GAS_TEST_MODEL"
export GAS_V8=1
```

随后按原方式启动 Web 后台并启用调度器，打开 /#agent。开关是进程级，作用于该实例的全部租户。启用后会抑制旧的即时自动回复和定时外发。缺失模型配置时仍停止旧自动发送。取消 GAS_V8 并重启会恢复原逻辑，切换前先核对旧跟进计划。默认 Docker 镜像未安装 V7 的额外依赖。

演示默认使用本地规划，添加 --flash 可启用云端回复。可选 GAS_V7_PROMPT=a 或 b 启用首轮云端路由，GAS_V8_MODEL_PLAN=1 允许兼容模型在前三步选择待查工具或转人工。开启前需核准文本与工具观察结果的数据范围。模型不能传入客户 ID、修改订单或调用发送。审批重查本地依据，不再次调用模型。真实云端规划、真实客户流量和实际投递尚未验证。

### 接口及调用方

- 工作台脚本 [gas-desk.js](../../src/static/assets/gas-desk.js) 调用 GET /admin/api/agent/workspace、POST /admin/api/agent/workspace/{cid}/{mid} 和 GET /admin/api/agent/wiki/{code}。审批以任务编号与一次性凭证绑定，返回草稿后调用收件箱。
- 原草稿接口供收件箱、工作台、演示与测试使用。V8 增加执行记录及可选 Wiki。原审批接口保留。独立演示额外开放本机模拟输入、确认和时间快进，仅操作临时数据库。
- MCP 的 select_set 允许省略频率与传入正小数功率。调用方为 V8 规划循环和 [MCP 冒烟测试](../../scripts/check_gas_mcp.py)。

### 验证

```sh
python -m unittest discover -s tests -p test_gas_v8.py -v
python scripts/check_gas_mcp.py --model "$GAS_TEST_MODEL"
node --test bridge/test/*.test.js tests/js/*.test.js
```

本地完整回归含 V3 缓存复现实验，共 188 项 Python 和 22 项 Node 测试通过。V8 新增 24 项，包含实际 MCP 子进程、模拟模型重规划、订单变化、客户隔离、修改回复后重启恢复与重复审批。未提供旧模型缓存时，历史缓存测试会跳过。V7 的 92 条冻结回放结果保持一致，属于旧版回归，不能当作 V8 的准确率。

## 可选的 DeepSeek Flash 回复

本地模式不调用 Flash。需云端答复时，先通过服务端环境注入 DEEPSEEK_API_KEY，或在官方 DeepSeek 地址下使用已有 LLM_API_KEY。不要把密钥写入代码或前端。

```sh
python scripts/demo_gas_v8.py --model "$GAS_TEST_MODEL" --flash
```

示例初始化不消耗额度。开启后新提问及重新生成可调用 [deepseek-flash](https://api-docs.deepseek.com/quick_start/pricing/)，会将本轮文本、已识别的项目条件和本地参考答案发往 DeepSeek，按官方价格计费。只输入获准处理的脱敏内容。订单、报价和识别到的联系方式跳过 Flash。审批重查本地依据和已展示的文本，不再调用 Flash。政策检查、机型选择、订单读取和消息发送权限仍由原有模块控制。界面单独标明模型生成、本地处理或失败兜底。无匹配机型时模型建议仅供人工参考。

在有 V8 配置的独立服务中，设置 GAS_V8_FLASH=1 即可启用。多租户部署必须在对应租户的 .env 设置开关和密钥，不读取其他租户的凭证。未授权的租户保持关闭。此开关与 V7 路由和 V8 工具规划开关独立。
