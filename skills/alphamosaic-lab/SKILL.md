---
name: alphamosaic-lab
description: 基于本地数据拟定受限策略实验、登记已有市场研究、保存新计划，或按原编号执行及核对已保存的计划。Use for local dataset experiments, read-only designs, saving new plans, running existing plans and reconciliation. 单个快照的一次费率追问优先使用研究服务的情景复算。
---

# 用固定数据检验假设

使用 `alphamosaic-lab` 本地实验服务。只做模拟，按用户语言回答。先写明可被推翻的假设、固定样本、基准、成本和失败条件。用户只要求拟案时列出设计，不登记数据、不保存计划、不启动试验。

1. 先看用户已有的编号。给出 `plan_id` 时，直接用 `research_plan_status` 核对冻结参数、事件和状态，跳到第 4 步，不再登记或新建计划。已有 `dataset_id` 时用 `research_datasets` 核对，无需登记。按需查 `research_strategies`、`research_plans` 和 `research_experiments`。编号有歧义时先澄清。
2. 需要定位原研究时，市场任务的 `job_id` 交给 `alphamosaic` 的 `research_status`，从回执取 `run_id`。没有编号时用 `research_recall` 从 `studies` 按时间和股票池定位。用 `alphamosaic-evidence` 的 `verify_study` 核对 `MARKET`、`COMPLETED` 和证据等级。只有明确授权登记时才用 `register_study_dataset(run_id=…)` 保存完整股票池和 SPY 日线。保留返回的 64 位 `dataset_id`、时间戳、来源和质量警告。该路径只有价格，不支持财报规则或历史成分。缺少数据时说明缺口，严禁用样例补行情。`FIXTURE` 只验证软件。
3. 只有明确要求保存新计划时才调用 `plan_research`。该操作会写入数据。仅要求保存时，返回冻结的 `plan_id` 和参数后停止。将下面的占位符替换为命中数据集的真实值。传入 `config` 对象，保持同一股票池和基准。总计最多六个试验，必须包含 realistic 成本，压力情景不得在看到收益后删除。

```json
{"config":{"dataset_id":"$dataset_id","question":"成本加重后，趋势规则相对持有的优势是否消失？","symbols":["AAPL","MSFT"],"benchmark":"SPY","strategies":["buy_and_hold","trend"],"cost_scenarios":["realistic","stress"],"max_trials":4}}
```

4. 核对 `plan_id`、数据摘要和所有试验。仅当用户明确要求执行、状态为 `FROZEN`、没有执行事件或在途提交时，才用原编号调用一次 `run_research_plan`。已有任务就续查，已有结果就读报告，不重跑。只有用户单独要求一次登记集试验时才选 `run_research_experiment`。
5. 提交响应 `READY` 表示收到请求。保留实验服务返回的 `job_id`，用 `lab_job_status` 续查。对 `QUEUED` 和 `RUNNING` 退避轮询，15 分钟后保留编号续查。遇到 `BUSY` 时保留原状态和编号，不重复提交。用户要求取消时用 `cancel_lab_job`，只能取消排队工作。运行中的试验仍受原时限约束，未确认前不要宣称已取消。
6. 用 `research_plan_report` 读取实际结果。宣称整份计划运行成功前，核对原 `plan_id`、报告的 `COMPLETED` 与试验明细。若从任务回执续查，还要核对 `result.plan.plan_id` 和 `result.status`。中断不代表进程已停止，明确要求核对中断且无活动任务时才用 `reconcile_research_plan`，它不会重跑。用 `compare_research_experiments` 对照最多十个真实实验编号，保留失败、不可比和部分结果。

给出编号、口径、净收益、成本、回撤、失败和缺失信息。区分曾经看过的样本、模拟与独立观察。禁止挑选赢家反复改参数、许诺跑赢基准或执行交易。
