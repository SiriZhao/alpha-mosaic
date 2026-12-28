# Would this strategy beat the S&P 500 without NVIDIA?

[Try the five scenarios](https://sirizhao.github.io/alpha-mosaic/#stress) · [中文交互版](https://sirizhao.github.io/alpha-mosaic/zh/#stress) · [CSV](nvda-stress.csv) · [Agent setup](../agent-suite.md)

**The lead disappeared.** With the same 15 basis points of cost on each side, the strategy went from 0.56 percentage points ahead of the S&P 500 Total Return index (SPTR) to 0.28 behind it. The largest contributor was identified **after** viewing the results. Excluding it tests dependence on one name. It gives no way to spot next year's winner.

**如果不选英伟达，还能跑赢吗？** 在这次历史模拟中不能。保持单边成本 15 个基点，重新排名、选股、调仓后，年化收益差从领先 0.56 个百分点变为落后 0.28 个百分点。只排除股票池中的 NVDA，标普总回报指数保持原样，组合里的 SPY 也可能间接持有它。最大贡献股通过事后归因确定。

## Five replays on the same dates · 同期五次重算

2015–2025 · 2,766 daily returns · USD · SPTR CAGR 13.55967% · historical simulation

| Scenario | Cost per buy or sell | Direct exclusion | Net CAGR | Gap vs SPTR (pp) | Max drawdown |
| --- | ---: | --- | ---: | ---: | ---: |
| `base` | 15 bp | — | 14.12% | +0.56 | −32.74% |
| `cost_30` | 30 bp | — | 13.72% | +0.16 | −32.78% |
| `cost_50` | 50 bp | — | 13.19% | −0.37 | −32.84% |
| `drop_1` | 15 bp | NVDA | 13.28% | −0.28 | −33.34% |
| `cost_30_drop_1` | 30 bp | NVDA | 12.87% | −0.69 | −33.39% |

Read down the first three rows to isolate trading costs. Compare the first and fourth rows to isolate direct selection. The gap is the difference between two compound annual growth rates, computed before rounding. Maximum drawdown measures the worst decline from an earlier portfolio peak.

前 3 行只变成本。第 1 行和第 4 行只变直接选股范围。1 个基点等于 0.01%，单边 15 bp 意味着每买入或卖出 1 万美元的证券，模型扣除 15 美元。年化差用未舍入的年化复合收益率相减，最大回撤为策略净值从前期高点到随后低点的最大跌幅。

## What the engine did · 实验设计

- **Universe and ranking.** The exploratory `large_profit` rule uses reconstructed historical constituents. Two years of positive net income are required. Profitability and momentum each get one part, the lower of the two annual profits gets two. The last term also favors large firms. The active sleeve targets 70%. The exclusion reruns ranking and trading with NVDA removed from direct picks. SPTR stays intact and SPY can retain indirect exposure.
- **Execution.** Signals use information available by the preceding close. Trades use the next adjusted close, with dividends already reflected. The continuous ledger starts with $100,000, charges 10 bp fees and 5 bp slippage per side at baseline, earns zero interest and has no final forced sale. CAGR uses 252 sessions per year. These are reconstructed returns, with no guarantee of executable fills or point-in-time vendor data.
- **Controls.** The predeclared `core_quality` returned 12.83% annualized. The simpler `earnings_core` returned 15.31%, but its peak single-stock weight reached 13.32% against a 5% limit and one exit lacked a quote. Three exits lacked quotes for `large_profit`. Assigning zero recovery instead of the last mark for those exits alone cut CAGR to 13.45%.
- **Inference.** The exploratory rule won 25 of 43 non-overlapping 63-session windows. The remaining 57 sessions count toward CAGR. The family-adjusted p-value for mean window excess was 0.9642. The 95% block-bootstrap interval for the annualized gap spans −1.47 to +2.46 pp. All 29 challengers failed at least one gate, including a required annualized lead of 3 pp. The development sample has already been seen. **No demonstrated alpha.**

探索规则要求连续两年净利润为正，盈利能力和动量各一份，两年净利润较低值占两份，因此会偏向大公司。信号以此前收盘可见信息为限，下一收盘按含分红的复权单位记账。假设三笔缺价退出全部无法回收，单独这一项就会把年化收益拉低到 13.45%。

固定主规则为 `core_quality`。探索规则只赢了 43 个完整窗口中的 25 个。校正后 p 值为 0.9642，年化差的 95% 重采样区间跨过零。2015–2026 年均已见，计分截至 2025 年末。29 个挑战者均未通过全部门槛。2027–2032 年的前向协议最早在 2033 年才允许独立复核，仍须满足数据与审查条件。

## Check the arithmetic · 复核汇总

Run this from the repository root with Python 3.12. It checks every published gap and the sign reversal. The CSV contains five rounded aggregate rows from the 0.8.0 archive study. Rebuilding the daily ledger requires independently licensed inputs.

在仓库根目录执行以下代码，可校验五行汇总的算术和符号。复算每日净值需要另备授权档案。网页只切换已记录的结果。

```python
import csv
from pathlib import Path

with Path("docs/reference/nvda-stress.csv").open(encoding="utf-8", newline="") as f:
    rows = list(csv.DictReader(f))
gaps = {}
for row in rows:
    gap = float(row["cagr_pct"]) - float(row["sptr_cagr_pct"])
    assert abs(gap - float(row["gap_pp"])) < 0.00002
    gaps[row["scenario"]] = gap
    print(row["scenario"], f"{gap:+.2f} pp")
assert len(rows) == len(gaps) == 5 and gaps["base"] > 0 > gaps["drop_1"]
```

[Inputs, benchmark checks and CLI](archive-guide.md) · [Attribution](active-attribution.md) · [Statistical tests](inference.md) · [Protocol](../../src/alphamosaic/enhanced/protocol.json) · [Release evidence](../releases/v0.8.0.md) · [Current status](../../CURRENT_STATE.md)
