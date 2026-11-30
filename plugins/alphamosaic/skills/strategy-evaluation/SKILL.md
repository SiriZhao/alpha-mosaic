---
name: alphamosaic-strategy-evaluation
description: Evaluate a transparent paper strategy with fixed inputs, costs, benchmarks, and honest validation limits.
---

Use when asked to inspect or evaluate a strategy using historical or forward paper evidence. Inputs should include the strategy, symbols, period, benchmark, costs, and rebalance rules when available.

Sequence:
1. Call `framework_matrix` and inspect the declared engine status. Discovery does not invoke an engine.
2. Call `run_backtest` or `evaluate_strategy` with an exposed strategy and explicit costs. Set `compare_analytics=true` when an independent analytics check is requested; this compares Alpha Mosaic's reference metrics with QuantStats on the same canonical replay, not a second execution engine. Do not describe the run as LEAN or another external engine unless the result names that engine and records a successful call.
3. Report metrics, observations, fees, benchmark, data quality, parameters, sample period, and warnings. QuantStats is analytics only; it does not source price data or validate a strategy.
4. Keep any in-sample selection separate from the final holdout. Do not tune against an out-of-sample result and then present it as untouched.
5. For prospective evidence, call `get_signal_history` and `get_forward_performance`; report pending and mature sample counts separately. Never infer forward performance from a backtest.

Use only a registered, configured, task-appropriate framework. On data or engine failure, report the error and do not substitute fixture or cached data. Historical retrieved prices are not necessarily PIT, survivorship-free, or complete for corporate actions. A successful software calculation is not demonstrated alpha or investment advice.

Output: immutable run/input identifiers if supplied; engine and status; strategy assumptions; gross/net metrics and benchmark basis; costs/turnover; sample and data limitations; validation boundaries; and `NO_ACTION` when evidence is not adequate.
