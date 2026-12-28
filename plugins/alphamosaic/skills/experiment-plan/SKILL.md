---
name: experiment-plan
description: Design, run or reconcile a bounded local strategy experiment on a registered AlphaMosaic dataset. Use for predeclared trial grids and cost scenarios, not ordinary stock screening.
---

# Test a fixed hypothesis

Use the portable plugin's `alphamosaic-local` server. Work only with registered dataset identifiers. Do not fetch a replacement, submit an external model task or treat a fixture as market evidence.

1. Read `research_datasets` and `research_experiments`. Check the instruments, benchmark, timestamps, adjustment basis, corporate action coverage and quality flags. If no suitable data are present, stop. For a design-only request describe the design without writes.
2. For a requested saved plan use `plan_research` with a configuration containing a dataset ID, question, symbols, benchmark, strategies and cost scenarios. Include realistic costs. Limit the grid to six trials, preserving every outcome. Read the saved plan via `research_plan_status`.
3. Only for requested execution of an unattempted frozen plan call `run_research_plan` once. A submission response of `READY` with a job ID acknowledges the request. Poll `job_status` with backoff for `QUEUED` or `RUNNING`. After 15 minutes report the ID and last state. When requested, `cancel_queued_job` can stop pending work. Running workers retain their deadlines.
4. Inspect `research_plan_report` for completed, partial and failed outcomes. With explicit permission use `reconcile_research_plan` only for an interrupted attempt after establishing that no worker is active. Check its job receipt separately from the original plan result.
5. For a single requested trial use `run_research_experiment` and the same polling rules. Use `compare_research_experiments` with at most ten saved experiment IDs. Never silently omit costs or failed attempts.

Report the dataset, plan and trial IDs with the declared comparison, failed trials and assumptions. Keep exploratory work separate from future independent results. No model credentials, brokerage access or execution.
