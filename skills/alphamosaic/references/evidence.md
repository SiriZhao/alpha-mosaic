# 按问题选取分区

以下键是工具名，值是单次调用参数。只把所选值传给相应工具。用实际返回编号替换 `$job_id` 和 `$run_id`。示例比较两只美股。

```json
{
  "research_start": {"symbols":["AAPL","MSFT"],"top":2,"extended":false,"freeze":false},
  "research_status": {"job_id":"$job_id"},
  "research_evidence": {"run_id":"$run_id","section":"overview"}
}
```

用户给出策略或成本时，可向 `research_start` 传 `strategy`、`fee_bps` 和 `slippage_bps`。默认 `multi_factor`，单边费率 10 bp，滑点 5 bp。成本均以基点计，范围 0–1000。按工具支持的名称选择策略，不把用户未指定的仓位、基准或周期写成已采用参数。

其余示例均为 `research_evidence` 的参数。按需选一项，保留同一编号和截止时间。

```json
{
  "stock": {"run_id":"$run_id","section":"stock","symbol":"AAPL"},
  "sources": {"run_id":"$run_id","section":"sources","symbol":"AAPL"},
  "portfolio": {"run_id":"$run_id","section":"portfolio"},
  "strategy": {"run_id":"$run_id","section":"strategy"}
}
```

- **个股与比较**。从 `overview` 的 `ranking` 与 `exclusions` 确认覆盖面。用 `stock` 查指定代码的动量、相对基准强弱、波动、回撤和缺失字段。单只股票没有横截面优势可言。池内未入选者仍可读取同一快照重算的因子，别补造名次。若排名高但相对强弱为负，检验是否整个样本都在落后。缺少基本面时不要推导估值便宜。
- **数据溯源**。用 `stock.snapshot.session` 核对交易日，用 `sources` 追到来源、已知时间和价格口径。指定 `symbol` 可看请求诊断与缓存记录，省略时返回每个代码的一条摘要。保存实际 `evidence_refs` 便于回查。若比较双方缺期、币种或复权不兼容，缩小结论范围。
- **组合**。先核对 `portfolio` 的实际覆盖和权重假设，再比较方差贡献与资金权重，结合最差五日窗口解释共同下跌风险。若有持仓缺失，不能用剩余标的冒充原组合。
- **策略**。检查 `strategy` 的策略名、完整股票池、成本、成交次数和同期基准口径。区分全样本、初始样本与滚动窗口，检查收益是否依赖少数窗口。情景对照使用 `paired_fold_returns` 的同窗基准，先核对 `paired_folds_truncated`、`evaluation_status` 和 `diagnostics`。各窗重新投入现金，合计成本和成交只描述独立试验。默认短历史通常不足以滚动验证。报告实际窗口数和缺失原因，不以今天的赢家回选历史样本。
- **同一快照的情景对照**。用户追问“滑点升到 20 个基点会怎样”时，直接调用 `research_scenario`，传原 `run_id` 与 `slippage_bps=20`。还可单独调整 `fee_bps` 或 `strategy`。省略的参数沿用原值，不重新取数，不写回原报告或冻结信号。比较 `baseline` 与 `scenario`，`delta` 为情景减基线，收益率差以小数表示。核对 `versions` 与样本外窗口数，样本不足时明确保留缺失。多次追问属于探索性分析，不能把挑出的最佳情景当作独立验证。
- **按申报时点选股**。至少两只股票，优先请求 `extended=true`。用 `price_strength` 看价格排名。`filing_strength` 看当年净利润和同比变化，`earnings_core` 看连续两年盈利及利润规模。两条财报规则可追加 `_buffer` 以减少换股，引用 `buffer.retained` 时要说明依据是上期目标。财报策略要求已配置 SEC 联系方式和原始年报，缺失时说明原因。通过 `research_evidence` 的 `section="selection"` 读取截止日权重、排除原因、申报编号和可用时间。当前名单不得代入历史窗口。
- **固定篮子**。只在用户明确要求时设置 `freeze=true`。对三个选股策略，通过 `section="forward"` 核对冻结状态。后续同池研究完成后再传 `followup_run_id`。仅可在第 63 个交易日收盘后报告 `OBSERVED_DIAGNOSTIC` 中的收益，明确标注分数份额、双边费用及无实际成交。禁止将 `PENDING_HORIZON` 当成零收益。历史重放不产生前向结果。
- **跑赢大盘的证据**。可用 `strategy="diversified_tilt"` 比较分散持仓候选。读取 `walk_forward.benchmark_consistency` 和 `same_universe_control`，分别报告相对 SPY 的完整窗口胜数、复合超额和相对同池买入持有的收益差。旧报告可能没有同池对照。缺窗时不以剩余窗口计算胜率，未成交或样本不足时不能宣称显著。即使通过历史筛查，也不能认定已有可持续超额收益。
