---
name: stock-analysis
description: Research one company or compare a small list using sourced data and clearly separated model opinions.
---

Use for an individual equity review or a bounded comparison. Inputs are one ticker, or 2–10 tickers for a comparison, plus a requested as-of date or question when supplied.

Sequence:
1. Call `provider_health` and `agent_capabilities`; check `framework_matrix` only if selecting an optional specialist capability.
2. Call `analyze_stock` for one ticker or `compare_stocks` for 2–10 tickers. Preserve identity, source URLs, timestamps, adjustment policy, quality labels, and missing fields.
3. For a requested portfolio synthesis of up to five stocks, call `research_portfolio` with those tickers, retain its exact `job_id`, then poll `job_status`. Stop on `READY`, `DEGRADED`, `FAILED`, or `CANCELLED`. `READY` includes the complete result. `DEGRADED` is terminal and may include a partial result; use it only when the `result` field is present. `FAILED` and `CANCELLED` have no usable result.
4. `QUEUED` and `RUNNING` are nonterminal. Stop client polling after 15 minutes, report the last state and `job_id`, and do not read an absent result. Queued work can be cancelled; running work cannot currently be stopped and may return `RUNNING_USE_DECLARED_WORKER_DEADLINE`.
5. Keep sourced observations distinct from `MODEL_INFERENCE`. Do not convert narrative into prices, financial facts, or probabilities.

Use the selected provider/framework only when its status and capability match the question. Do not claim a source was queried because it is listed in the registry. Respect rate limits and return the provider's failure state without substituting a fixture.

For TradingAgents, use `submit_agent_research` only after checking its capabilities and receiving explicit authorization for external data transfer and any quota use. Preserve the task ID and idempotency key through `agent_task_status` and `agent_task_result`; model text remains `MODEL_INFERENCE`, with sources and missing citations attached separately.

If identity, freshness, or evidence checks fail, say what failed and return `INSUFFICIENT_EVIDENCE` / `NO_ACTION`. Historical prices may be revised; filings and financial periods are not PIT-qualified merely because they are available now.

Output: as-of time, identity, sourced facts and citations/URLs, fundamental fields and missingness, trend/factor evidence, risks and counterarguments, external service states, and data limitations. Avoid unsupported price targets or return probabilities.
