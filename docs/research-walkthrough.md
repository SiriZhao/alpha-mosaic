# What changed when we doubled slippage?

**Doubling slippage cut the strategy's out-of-sample return by 0.43 percentage points.** The strategy already trailed SPY by 21.19 points. The widest gap came from March 23 to June 22, 2026. SPY gained 13.12% while the strategy lost 2.78% at baseline and 2.83% with higher slippage.

![Five matched test windows. Higher slippage reduced every return. The strategy beat SPY in windows two and five.](assets/slippage-study.svg)

## Ask the Skill

Try these example prompts with the [AlphaMosaic Skill](../skills/alphamosaic/SKILL.md) in a [connected workspace](../README.md).

> Compare AAPL, MSFT and JPM over two years. Which stock contributes the most risk at equal weights? Test the multi-factor strategy against SPY out of sample with a 10 bp fee and 5 bp slippage each way.

> Use the same snapshot. Double slippage to 10 bp. Did the strategy still beat SPY in the same windows? Show the simulated costs. Don't fetch new prices.

Your host model interprets the evidence. AlphaMosaic computes the figures locally. For this walkthrough we verified a saved study directly through the installed stdio MCP server, without invoking a model.

## Compare the same five windows

| Out-of-sample measure | 5 bp slippage | 10 bp slippage |
|---|---:|---:|
| Compounded net return | +6.85% | +6.42% |
| Maximum drawdown | −20.80% | −20.96% |
| Simulated execution costs | $1,477.33 | $1,967.30 |
| Fills | 34 | 33 |
| Windows ahead of SPY | 2 of 5 | 2 of 5 |

SPY gained **28.04%** and QQQM **38.92%** over the same windows. Both benchmarks use frictionless price returns from each window's first open to its last close. The strategy beat SPY in windows two and five under both assumptions. The fill count changed, so a flat deduction would miss part of the effect.

Each window starts with $100,000 in simulated cash and 126 prior sessions of signal history. We sum costs across resets and compound returns over five complete 63-session windows. That scores 315 sessions and leaves the final 61 unscored. The separate 502-session replay returned +6.47% and +5.83%, respectively.

## Check the ranking against the risk

At the December 16, 2026 close, **AAPL ranked first** despite a 63-session decline of 3.14%. It beat SPY by 5.59 percentage points over those sessions. The scan was partial. AAPL lacked return on equity, revenue growth and earnings yield.

**MSFT contributed 42.4% of portfolio variance** with only a third of the weight. That estimate uses the latest 63 daily returns. It describes an equal-weight portfolio, separate from the earlier strategy windows.

The replay started with all three stocks before ranking. At each decision it required positive 63-session momentum and ranked eligible stocks on momentum, trend and lower volatility. AAPL's final rank had no influence on earlier selections.

## Verify the result

Run `5cea2b9b0d97469dbfe7f808c3990a86` belongs to the original workspace. Both scenarios used AlphaMosaic 0.5.0 and a cutoff of 2026-12-17 12:17 UTC.

1. Find an existing study with `research_recall({})`. For a new one, call `research_start` once with the JSON below and poll `research_status` with the `job_id`. Keep the returned `run_id` and check any warnings.
2. Pass that ID to `research_evidence` with one `section` per call. Check `overview`, `stock` with `symbol="AAPL"`, `portfolio`, `sources` and `strategy`. The baseline windows point to `study.json#/strategy/result/walk_forward`.
3. Call `research_scenario` with that `run_id` and `slippage_bps=10`. Compare `baseline.walk_forward` and `scenario.walk_forward`. Verify `paired_folds_truncated=false` before compounding `paired_fold_returns` as `product(1 + return) − 1`.

All five windows were present. The four compounded series matched their reported returns within 1e-12. Re-reading `strategy` returned identical evidence.

```json
{
  "symbols": ["AAPL", "MSFT", "JPM"],
  "strategy": "multi_factor",
  "extended": true,
  "fee_bps": 10,
  "slippage_bps": 5,
  "freeze": false
}
```

A new snapshot can produce different dates and results. The standard 100-bar preview is too short for even one complete test window.

**Evidence limits.** Market History supplied 502 historical, unadjusted USD daily bars per symbol, including both benchmarks. The comparison was `READY`. Both evaluations remained `DEGRADED`. History is reconstructed, corporate actions and delistings are unverified, and fills approximate next-session opens. The fixed stock list carries survivorship risk. We froze no signals for forward tracking. This historical test provides no demonstrated alpha.

[Research methodology](reference/RESEARCH_METHODOLOGY.md) · [Walk-forward implementation](../src/alphamosaic/evaluation/validation.py)
