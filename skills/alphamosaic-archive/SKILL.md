---
name: alphamosaic-archive
description: 核对已保存的标普 500 历史成分回放与含息指数，检查成本翻倍、最大贡献股和规则稳健性。Use for S&P 500 historical membership, SPTR comparisons or contributor exclusions in AlphaMosaic. 普通股票研究和未来观察日历有独立入口。
---

# 复核历史成分与含息基准

使用宿主提供的 `alphamosaic` 研究服务和 `alphamosaic-evidence` 核验服务。沿用用户语言，仅做模拟研究。

1. 有 `run_id` 时直接核验。否则用 `research_recall` 的 `archive_runs` 找匹配记录，优先已完成的完整家族。需要规则定义时查 `archive_registry`，区分登记、执行和通过检验。用户只要求查旧报告时不要启动计算。
2. 明确要求新研究且本地有验证过的历史档案时，调用一次 `research_start(strategy="sp500_archive")`，省略股票代码、冻结与成本参数。仅在明确要求重算完整家族时选 `sp500_archive_full`。缺档案时保留 `ARCHIVE_MISSING`，说明应配置独立取得的 LocalData。不得代入今天的成分、样例或 SPY。
3. 保存 `job_id`，依次用 `research_status` 检查进度。排队和运行时退避，15 分钟后报告编号供续查，不重复提交。用户要求中止时调用 `cancel_queued_job` 并等终态。终态若没有研究编号，用 `research_recall` 的 `archive_runs` 查找同次同模式的中断记录，有歧义时不猜。用户明确要求续跑时才按原模式用 `resume_archive` 传历史研究编号，不能把任务编号当成研究编号。没有 `run_id` 或校验失败时停止定量结论。
4. 用 `verify_study` 核对编号、类型 `ARCHIVE`、截止日、输入摘要和完整性，再用 `research_evidence(section="archive", run_id=…)` 查看年度表。明确 `primary` 是预设的 core_quality，`representative` 是探索结果。基准是美元含息 SPTR，SPY 单列。看到 `READY` 仍须看策略判定。
5. 用同一编号的 `research_scenario`，传 `strategy="core_quality"` 先看 15 bp，再传 `fee_bps=10, slippage_bps=20` 看 30 bp，最后在 30 bp 加 `exclude_top=true`。仅比较该批已保存的规则，必要时独立复核 large_profit 和 earnings_core。剔除对象按成本及规则分别确定，属于事后诊断。

报告年度净收益、年化差（百分点）、回撤、未定价退出、被剔除证券和失效条件。给出编号、`evidence_refs` 与本地报告入口。标明 `HISTORICAL_RECONSTRUCTED`、重建的下一收盘和最后账面回收假设。历史样本已经看过，保留 `NO_DEMONSTRATED_ALPHA`。
