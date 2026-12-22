# V11 · 对比机型、核对资料与处理纠错

按 [V8 环境准备](../gas-v8/README.md) 安装依赖并设置本地编码器路径。在仓库根目录运行以下命令，再打开[本机工作台](http://127.0.0.1:18811/)。

```sh
python scripts/demo_gas_v8.py --model "$GAS_TEST_MODEL" --port 18811 --v11
```

命令行演示使用临时数据库，退出后清理。演示不连接 WhatsApp，默认离线。可选的 `--flash` 使用服务端环境变量 `DEEPSEEK_API_KEY`，会向模型服务传递部分模拟问题和上下文。请只用合成信息体验。现有服务沿用 V8 的模型与目录配置，并启用 `GAS_V8=1`、`GAS_V9=1`、`GAS_V10=1`、`GAS_V11=1`。多租户模式按租户配置 V9 至 V11。切换版本后重新生成草稿。

## 工作台验收

| 输入 | 预期结果 |
| --- | --- |
| 对比 BG-180 和 BG-320 | 展示功率、燃料、工况、频率、电压和干重。查看依据可核对出处。草稿需要人工批准。 |
| 对比 BG-180 和 BG-320，目标 200 kW，50 Hz，现场电压 400 V | 按当轮明确条件标出不符项，交工程师复核。无冲突不表示可用于现场。 |
| 沼气项目需要哪些气源资料？ | 显示模拟手册章节，提供待审清单。 |
| 监控离线，有类似案例吗？ | 案例只供内部核对，转售后处理。 |
| 现场燃气报警，紧急求助 | 优先转人工，不引用普通案例，不生成处置草稿。 |

每次最多对比三个完整型号、查询两个资料主题。系统交叉核验规格库与产品 Wiki，缺失或不一致时交人工核对。演示目录、手册、案例全部虚构。初筛只核对当轮明确条件，不计算降额，不承诺选型或报价。

## 纠错和更新

1. 在最新询盘的「查看依据」或「项目资料」中选择具体引用，填写说明并提交资料纠错。当前租户暂停使用关联引用生成或批准草稿。
2. 在「资料纠错」中审核。驳回后解除本条限制，采纳后保持旧引用停用。纠错备注仅供内部复核，不写入知识库或客户消息。未强制提交人与审核人分离。
3. 在源文件中完成核对和修订。规格书沿用原有结构化目录导入。手册或案例先整理成审核通过的 UTF-8 Markdown，按下列格式分节，文件开头直接写二级标题。

```md
## load | zh | 负荷资料
请提供日常负荷与最大启动负荷。
```

支持 `altitude`、`load`、`fuel`、`parallel`、`alarm`、`offline` 六个主题及 `zh`、`en` 两种语言。每个文件不超过 2,000,000 字节，正文每节 1 至 800 字符，每次共 1 至 1,000 节。参考[模拟资料](../../tests/fixtures/gas_v11/)。将 TENANT_DIR 指向目标租户数据目录，传入全套已审核文件。以下命令完整替换手册索引。

```sh
python scripts/index_gas_v11.py --model "$GAS_TEST_MODEL" --data "$TENANT_DIR" approved/*.md
```

手册索引使用 SQLite FTS5 和本地语义向量合并排序。每个命中主题取同语言的一节，记录文件名、章节和文件摘要。修订后重新生成草稿并核对新引用。请将真实租户资料保留在仓库之外。

## 接口和回归

管理台和本地演示共用以下调用点，路径前缀为 `/admin/api/agent`。

| 请求 | 前端调用与用途 |
| --- | --- |
| GET /workspace | loadGasDesk 读取 v11 标志、comparison 和 sources |
| GET /corrections | showCorrections 列出纠错记录 |
| POST /corrections | sourceForm 提交 cid、mid、trace、source、note |
| POST /corrections/{note_id} | showCorrections 提交 decision，取 accepted 或 rejected |

```sh
python -m unittest discover -s tests -p 'test_gas_v11.py' -v
python scripts/eval_gas_v10.py --v11 --model "$GAS_TEST_MODEL" --out benchmark-v11
```

619 条单轮合成回放曾用于调试，仅用于回归。该批没有触发多机型对比，机型对比、证据失效和纠错等另由专项测试覆盖。真实客户回复质量和真实设备适用性尚未验证。
