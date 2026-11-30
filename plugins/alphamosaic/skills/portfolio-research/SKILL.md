---
name: alphamosaic-portfolio-research
description: Compare evidence across a small research portfolio while preserving provider and model disagreement.
---

Use when the user provides up to five symbols and wants a shared research view, exposure comparison, or multi-source synthesis. Ask for investment horizon or benchmark only when it materially changes the requested analysis; otherwise report the missing assumption.

Sequence:
1. Call `provider_health` and `framework_matrix`; report which sources are installed/configured and which remain unavailable.
2. Call `research_portfolio` with the provided symbols and requested profile (`FAST`, `BALANCED`, or `DEEP`).
3. If it returns a `job_id`, poll `job_status` until `COMPLETED`, `DEGRADED`, `FAILED`, or `CANCELLED`.
4. Compare evidence coverage, risk, shared-source dependencies, disagreement, and missing fields. Keep each provider outcome and its timestamps attached to its source.

Use an external framework only if its registry status supports the requested operation. A static framework listing is discovery, not proof of an invocation. Never treat Danelfin scores or AI narrative as return probabilities or market observations. Do not imply a portfolio optimizer was called unless a validated optimizer result is present.

If jobs or providers fail, preserve the failure and report partial scope. Do not replace failed sources with simulated data. Make clear that the feature is research-only and not connected to an account.

Output: symbols and as-of cutoff; source coverage and quality; individual and shared risks; disagreements; assumptions; missing inputs; job status; and a concise conclusion with `NO_ACTION` when evidence is insufficient.
