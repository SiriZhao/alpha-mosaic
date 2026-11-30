---
name: alphamosaic-market-scan
description: Discover a bounded set of current market candidates from sourced and explicitly qualified evidence.
---

Use this skill when asked to screen a market, compare a watchlist, or find research candidates.

Inputs: accept a requested universe, explicit tickers, maximum candidate count, and any sector or liquidity constraints. Do not invent a universe when the data provider cannot supply one.

Sequence:
1. Call `provider_health` and `framework_matrix` to establish provider and capability state.
2. Call `scan_market` once for a fresh bounded scan. Preserve its `run_id`, `cutoff`, provider statuses, exclusions, and evidence quality.
3. Call `rank_opportunities` only for that returned run; never rank without a matching current `run_id`.
4. If the result supports deeper review, pass only those candidates to `research_portfolio` and poll `job_status` until terminal.

Prefer the configured OpenBB/provider path for sourced market observations. Use other frameworks only when the registry says the relevant adapter is usable and the task fits its declared capability. A ranking is a heuristic, not an expected return or probability.

If the scan is `EMPTY`, `DEGRADED`, or fails, report that status and the concrete limitation. Do not fill missing values with fixtures, cached stale outputs, model text, or guessed prices. Label current-universe and reconstructed-history survivorship/PIT limits.

Output: scan time and run ID; candidate evidence and source/quality labels; exclusions; missing fields; provider status; risk flags; and a concise `NO_ACTION` conclusion when evidence is inadequate.
