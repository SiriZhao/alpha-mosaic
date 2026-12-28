---
name: multi-agent-research
description: Coordinate bounded external research frameworks while preserving task identity, sources, usage and limitations.
---

Use when a user specifically asks to involve an external research framework. This Skill performs research only and never routes orders or account actions.

Sequence:
1. Call `agent_capabilities` and inspect `ADAPTER_PRESENT`, `INSTALLED`, `CONFIGURED`, and `AUTHENTICATED` evidence. Do not infer later maturity states from an earlier one.
2. Confirm the requested symbol, cutoff, data route, model/provider and maximum scope. Keep the prompt under the tool limit and avoid secrets, arbitrary paths, commands or environment values.
3. Only with explicit authorization for external data transfer and any quota use, call `submit_agent_research` once with a stable idempotency key. A capability check or a request for an offline synthesis does not authorize submission.
4. Poll `agent_task_status` for the returned task ID. `QUEUED` and `RUNNING` are nonterminal. Stop after 15 minutes, or immediately on `COMPLETED`, `PARTIAL`, `FAILED`, `CANCELLED`, `TIMEOUT`, `AUTHORIZATION_REQUIRED`, `DATA_INSUFFICIENT`, `INTERRUPTED`, or `UNKNOWN`.
5. Read `agent_task_result` only after a terminal state. Preserve the framework version, process exit code, event protocol, usage, sources, missing citations, evidence IDs, raw-output hash and diagnostics.
6. Use `cancel_agent_task` when the user cancels an owned task. Label narrative claims `MODEL_INFERENCE`. Keep market observations and SEC facts sourced independently. Explain disagreement and missing evidence instead of averaging it away.

If a framework is unavailable, authentication is missing, or the worker was interrupted, report the concrete state and continue with independent local or data-provider work. Never replace a blocked external call with fixture output and never automatically retry a task that may have consumed quota.
