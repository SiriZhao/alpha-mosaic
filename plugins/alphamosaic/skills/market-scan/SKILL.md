---
name: market-scan
description: Discover a bounded set of current market candidates from sourced and explicitly qualified evidence.
---

Use this skill when asked to screen a market, compare a watchlist, or find research candidates.

Inputs: accept a requested universe, explicit tickers, maximum candidate count, and any sector or liquidity constraints. Do not invent a universe when the data provider cannot supply one.

Sequence:
1. Call `provider_health`, `framework_matrix`, and `agent_capabilities` to establish provider and Agent capability state.
2. Call `scan_market` once for a fresh bounded scan. Preserve its `run_id`, `cutoff`, provider statuses, exclusions, and evidence quality.
3. Call `rank_opportunities` only for that returned run; never rank without a matching current `run_id`.
4. If deeper review is requested, pass at most five candidates to `research_portfolio`, retain the returned `job_id`, and poll `job_status`.

Job status contract: `QUEUED` and `RUNNING` are nonterminal. `READY` means a complete result is present. `DEGRADED` is terminal and includes a partial result when its `result` field is present; report the missing scope. `FAILED` and `CANCELLED` are terminal and have no usable result. Client polling must stop after 15 minutes even if the server still reports a nonterminal status. Do not read a result unless `job_status` contains it. Queued work can be cancelled with `cancel_queued_job`; a running thread cannot currently be stopped, so cancellation may return `RUNNING_USE_DECLARED_WORKER_DEADLINE`.

For a combined study, use `run_study` once with the original watchlist of up to ten tickers. Poll `job_status` and use `get_study_report` with the returned `run_id`. Keep the full pre-ranking universe for replay. Check the strategy benchmark coverage and walk-forward status separately. The 100-session preview has insufficient history for rolling validation.

Use the configured provider for sourced market observations. Use other frameworks only when the registry says the relevant adapter is usable and the task fits its declared capability. A ranking is a heuristic, not an expected return or probability.

Only after explicit authorization for external data transfer and any quota use, submit a bounded question with `submit_agent_research` after `agent_capabilities` shows an installed and configured framework. Preserve the idempotency key, poll `agent_task_status`, then read `agent_task_result`; never force a call when the framework is unavailable.

If the scan is `EMPTY`, `DEGRADED`, or fails, report that status and the concrete limitation. Do not fill missing values with fixtures, cached stale outputs, model text, or guessed prices. Label current-universe and reconstructed-history survivorship/PIT limits.

Output: scan time and run ID; candidate evidence and source/quality labels; exclusions; missing fields; provider status; risk flags; and a concise `NO_ACTION` conclusion when evidence is inadequate.
