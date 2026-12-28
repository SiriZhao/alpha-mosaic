---
name: portfolio-research
description: Compare evidence across a small research portfolio while preserving provider and model disagreement.
---

Use when the user provides up to five symbols and wants a shared research view, exposure comparison, or multi-source synthesis. Ask for investment horizon or benchmark only when it materially changes the requested analysis; otherwise report the missing assumption.

Sequence:
1. Call `provider_health`, `framework_matrix`, and `agent_capabilities`; report which sources are installed/configured and which remain unavailable.
2. Call `research_portfolio` with the provided symbols and requested profile (`FAST`, `BALANCED`, or `DEEP`).
3. If it returns a `job_id`, preserve it exactly and poll `job_status` for that ID. Stop immediately on `READY`, `DEGRADED`, `FAILED`, or `CANCELLED`. `READY` includes a complete `result`. `DEGRADED` is terminal and includes a partial `result` only when the field is present; report what is missing. `FAILED` and `CANCELLED` do not provide a usable result.
4. Treat `QUEUED` and `RUNNING` as nonterminal. Stop client polling after 15 minutes, report the last state and `job_id`, and do not read an absent result. `cancel_queued_job` can cancel queued work; running work cannot currently be stopped and may return `RUNNING_USE_DECLARED_WORKER_DEADLINE`.
5. Compare evidence coverage, risk, shared-source dependencies, disagreement, and missing fields. Keep each provider outcome and its timestamps attached to its source.

Use an external framework only if its registry status supports the requested operation. A static framework listing is discovery, not proof of an invocation. Never treat Danelfin scores or AI narrative as return probabilities or market observations. Do not imply a portfolio optimizer was called unless a validated optimizer result is present.

Only after explicit authorization for external data transfer and any quota use, use one bounded TradingAgents `submit_agent_research` request per declared idempotency key, poll `agent_task_status`, and read `agent_task_result` only after a terminal state. Preserve disagreements, sources, missing citations, usage, and interruption state. Use `cancel_agent_task` when cancellation is requested and do not resubmit the same external call automatically.

If jobs or providers fail, preserve the failure and report partial scope. Do not replace failed sources with simulated data. Make clear that the feature is research-only and not connected to an account.

Output: symbols and as-of cutoff; source coverage and quality; individual and shared risks; disagreements; assumptions; missing inputs; job status; and a concise conclusion with `NO_ACTION` when evidence is insufficient.
