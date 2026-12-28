---
name: alphamosaic-lab
description: 登记已有市场研究的价格快照，设计受限策略实验、冻结成本情景、读取或核对试验记录。Use for reproducible AlphaMosaic dataset experiments, bounded research plans and reconciliation. 单个快照的一次费率追问优先使用研究服务的情景复算。
---

# 用固定数据检验假设

使用 `alphamosaic-lab` 本地实验服务。只做模拟，按用户语言回答。先写明可被推翻的假设、固定样本、基准、成本和失败条件。用户只要求拟案时列出设计，不登记数据、不保存计划、不启动试验。

1. 原研究编号未知时，用 `alphamosaic` 的 `research_recall` 从 `studies` 按时间和股票池定位，再用 `alphamosaic-evidence` 的 `verify_study` 核对。只拟案时不登记，找不到时说明缺失。读 `research_datasets`、`research_strategies`、`research_plans` 与必要的 `research_experiments`。已存在的计划用 `research_plan_status` 看冻结参数、事件和实际状态。已完成的读取 `research_plan_report`，不要重跑。
2. 需要从已有研究登记时，先用 `alphamosaic-evidence` 的 `verify_study` 核对 `MARKET`、`COMPLETED` 和证据等级，再用 `register_study_dataset(run_id=…)` 保存完整股票池和 SPY 日线。保留返回的 64 位 `dataset_id`、时间戳、来源、质量警告。该路径只有价格，不支持财报规则或历史成分。缺少数据时说明缺口，严禁用样例补行情。`FIXTURE` 只验证软件。
3. 明确要求保存或执行时，调用 `plan_research`。将下面的占位符替换为命中数据集的真实值。传入 `config` 对象，保持同一股票池和基准。总计最多六个试验，必须包含 realistic 成本，压力情景不得在看到收益后删除。

```json
{"config":{"dataset_id":"$dataset_id","question":"成本加重后，趋势规则相对持有的优势是否消失？","symbols":["AAPL","MSFT"],"benchmark":"SPY","strategies":["buy_and_hold","trend"],"cost_scenarios":["realistic","stress"],"max_trials":4}}
```

4. 核对冻结后的 `plan_id`、数据摘要和所有试验。用户要求运行时对未执行计划调用一次 `run_research_plan`。只有用户单独要求一次登记集试验时才选 `run_research_experiment`。遇到 `BUSY` 时保留原状态和编号，不重复提交。提交响应 `READY` 表示收到请求，持 `job_id` 调 `lab_job_status`，不要用市场研究的查询工具。对 `QUEUED` 和 `RUNNING` 退避轮询，15 分钟后保留编号续查。用户要求取消时用 `cancel_lab_job`，只能取消排队工作。运行中的试验仍受原时限约束，继续用 `lab_job_status` 核对终态，未确认前不要宣称已取消。
5. 读取实际计划状态与报告。中断不代表进程已停止，明确要求核对中断且无活动任务时才用 `reconcile_research_plan`，它不会重跑。用 `compare_research_experiments` 对照最多十个真实实验编号，保留失败、不可比和部分结果。

给出编号、口径、净收益、成本、回撤、失败和缺失信息。区分曾经看过的样本、模拟与独立观察。禁止挑选赢家反复改参数、许诺跑赢基准或执行交易。
