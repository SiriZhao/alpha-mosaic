---
name: alphamosaic-risk
description: 分析美股等权组合的方差贡献、分散度、共同下跌、回撤或最差五个交易日。Use for AlphaMosaic portfolio attribution and correlated drawdown questions. 不读取实际账户，也不把等权诊断解释成用户自己的持仓表现。
---

# 解释风险来自哪里

使用 `alphamosaic` 的日线研究及 `alphamosaic-evidence` 的本地校验。回答时保留用户指定的股票池、期间与权重假设。

- 问现有组合时，沿用指定的 `run_id`，或用 `research_recall` 按股票和时间找到报告。要查旧记录且找不到时说明证据缺失，不重跑。用户明确要求新研究时才调用 `research_start`，传 1–10 个不同代码，`freeze=false`。超过上限不可静默截断。
- 通过 `research_status` 按 `job_id` 退避轮询，15 分钟仍未完成时返回编号。仅在 `READY` 或 `DEGRADED` 且有研究编号时继续。用 `verify_study` 检查 `MARKET` 类型、证据等级、截止日和完整性。失败时停止。
- 针对同一编号调用 `research_evidence`，先看 `overview` 的股票池与排除项，再看 `portfolio` 的嵌套字段 `portfolio.status`。只有 `COMPUTED` 能用于风险归因。若数据无效、日期未对齐或口径不一致，报告缺口并保留原股票池。按需查 `sources`。
- 说明实际日期、观察数、等权假设和复权方式。以资金权重为参照解释有符号的方差贡献，负值可能来自对冲，空值不能当零。展示相关性、年化波动、起始等权后自然漂移的回撤及最差五日区间。成本和前瞻预测不在这个窗口内。
- 用户指定非等权时指出口径差异。只能将等权结果作为单列参照，不声称已计算实际权重。需要成本敏感性时用 `research_scenario` 检查策略回放，分开标注两个口径。

用提问语言说明最大风险来源、反例和下次复核条件，引用编号与 `evidence_refs`。保留 `FIXTURE` 等原始标签，不下单或建议仓位操作。
