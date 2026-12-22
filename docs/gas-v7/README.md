# V7　海外售前 Agent 的工具选择实验

[打开离线评测页](demo.html) · [会话与审批看板](monitor.html) · [逐题明细](ab.json) · [自动化测试](regression.log) · [MCP 实测](mcp.log)

下载仓库后直接用浏览器打开本目录的 `demo.html`，可切换到会话与审批看板。页面只读入合成样本，反馈保存于当前页面，刷新后复原。

建议维持默认关闭。Prompt B 在 92 条合成输入中通过 85 条，新增 4 条干重回答，但把“农场有沼气，帮我选型”转给了人工，漏问功率和工况。首选工具命中率仅为 28/69。下一轮优先用独立样本检验关键词扩展能否以更低成本覆盖相同需求。

|设置|多轮 18|目录 58|补充 16|合计|工具命中|约束回退|
|---|---:|---:|---:|---:|---:|---:|
|原规则|18|58|6|82|不调用|0|
|语义选项 A|16|37|6|59|11/69|31|
|语义选项 B|17|58|10|85|28/69|41|

### 两条询盘对照

|客户原话|规则|Prompt B 与程序校验|复核依据|
|---|---|---|---|
|NG-210 how many kilos without packing?|转人工|识别为干重，草稿给出 2900 kg|[示例规格书](../../tests/fixtures/gas_v4/DemoSpec.pdf)第 2 页|
|农场有沼气，帮我选型。|追问所需功率和运行工况|直接转人工，漏掉追问|[多轮场景](../../scripts/demo_gas_v5.py)第一轮|

<details><summary>展开本地售前草稿界面示例（模拟客户）</summary>

![售前草稿和人工复核界面](../screenshots/agent-review.png)

</details>

### 评测口径

- 18 轮来自 8 个模拟会话，各组共用原规则已批准的上轮上下文。逐轮校验动作、指定答案与证据页，联查同时验证订单状态。测量范围不包括错误跨轮累积。原 500 条意图样本未在本次重新评分。
- 9 条前置策略命中，其余 83 条分别交给本地 Qwen3-0.6B 4bit。每次从 10 个单 Token 标签中按最高分选一个。语义选项 A/B 的输入量分别为 21510 和 30059 Token，输出各 83 个。工具命中只计有预设首选工具且进入模型的 69 条，排除 14 条无唯一首选工具的目录和补充转人工题。最终通过可能依靠规则回退，不能当作模型命中。
- [初测](before.json)使用字母选项，A/B 各通过 80 条。问颜色、生产厂家都误出功率草稿。[固定原预测仅补字段校验](guard/ab.json)后各通过 82 条。再把字母选项换为语义词取得上表结果。已使用这些题调整系统，结果只作工程回归。目录、订单与用户均为虚构。未验证真实云模型效果、真实客户采用率或线上费用。
- [测试日志](regression.log)包含 48 项 V4–V7 测试、13 项售前助手测试、4 项管理台资源测试、5 项 JS 测试。V7 的 15 项已计入其中。V6 固定评测报告与前版逐字节一致。独立 MCP stdio 测试另验证 4 个场景。云端 Function Calling 使用真实 OpenAI SDK 和模拟 HTTP 响应，本地 MLX 实验仅测选择。本地实验未上线，也未发送消息。

## 接入范围

|工作副本文件及行号|用途|
|---|---|
|src/gas_v7.py:76、134、169|OpenAI 兼容工具请求，字段及订单范围检查，LangGraph 规划与回退|
|src/gas_review.py:54、76、102|按开关选择规划器，将路由绑定到一次性审核凭证，审批时重查事实|
|src/static/assets/conversations.js:330、348|调用草稿接口并显示可选 planner 信息|
|src/static/assets/gas-monitor.js:111|展示 Prompt 版本、用量、估价、重试与回退|
|scripts/gas_mcp.py:14|提供 lookup_spec 和 select_set 两个只读工具，独立进程绑定单一目录。图内直接复用本地检索|
|scripts/eval_gas_v7.py:63、tests/test_gas_v7.py:25|固定预测回放、端到端评分、SDK 和人工审核测试|

原草稿接口返回值新增可选 planner。调用方包括管理台、演示脚本和测试。原审批接口不变。策略拦截先于模型。每次只接受一个白名单工具及空参数，客户身份和订单均由本地查询确定。超时、连接错误、429 和 5xx 最多重试一次。费用需要设置 GAS_V7_INPUT_USD_PER_M 和 GAS_V7_OUTPUT_USD_PER_M，用量不完整或单价缺失显示未计价。

只有在既有 V5 租户目录及 WHATSAPP_GAS_V5_MODEL 已配置时，显式设置 GAS_V7_PROMPT 为 a 或 b 才启用云端路由。取消变量可退回原流程。启用后会向已配置的模型服务传递当前文本和部分规格上下文，邮箱及部分电话号码经过遮盖，仍可能存在姓名、地址等敏感字段。真实业务接入前需核准数据范围及模型服务。不要将模拟目录导入真实租户。

## 离线复跑

在仓库根目录执行。使用 Python 3.13 和支持 FTS5 的 SQLite。[编码器固定版本](https://huggingface.co/Xenova/paraphrase-multilingual-MiniLM-L12-v2/tree/2c4055b12046f11709e9df2c122e59ffbdc2f900)中的 tokenizer.json 和 onnx/model_quantized.onnx 放在同一 model 目录。本目录提供冻结预测，无需 GPU 就能复算最终结果。

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-gas-v7.txt
export GAS_TEST_MODEL="$PWD/model"
python -m unittest discover -s tests -p 'test_gas_v[4567].py' -v
python scripts/check_gas_mcp.py --model "$GAS_TEST_MODEL"
python scripts/eval_gas_v6.py --model "$GAS_TEST_MODEL" --out rerun/regression
cp docs/gas-v7/predictions.json rerun/
python scripts/eval_gas_v7.py --model "$GAS_TEST_MODEL" --out rerun
cmp docs/gas-v7/ab.json rerun/ab.json
```

在 Apple Silicon 上重新推理时，另建独立环境，将 [Qwen3 权重与分词器](https://huggingface.co/mlx-community/Qwen3-0.6B-4bit/tree/73e3e38d981303bc594367cd910ea6eb48349da8) 放入 qwen 目录。模型文件不随包分发。

```sh
python3 -m venv .mlx
.mlx/bin/python -m pip install -r requirements-mlx-v7.txt
python scripts/eval_gas_v7.py --model "$GAS_TEST_MODEL" --out rerun --prepare
.mlx/bin/python -I scripts/gas_mlx_worker.py --model qwen --jobs rerun/jobs.json --out rerun/predictions.json --labels words
python scripts/eval_gas_v7.py --model "$GAS_TEST_MODEL" --out rerun
```
