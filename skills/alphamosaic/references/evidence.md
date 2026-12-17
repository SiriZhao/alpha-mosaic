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
- **跑赢大盘的证据**。可用 `strategy="diversified_tilt"` 比较分散持仓候选。读取 `walk_forward.benchmark_consistency` 和 `same_universe_control`，分别报告相对 SPY 的完整窗口胜数、复合超额和相对同池买入持有的收益差。旧报告可能没有同池对照。缺窗时不以剩余窗口计算胜率，未成交或样本不足时不能宣称显著。即使通过历史筛查，也不能认定已有可持续超额收益。
