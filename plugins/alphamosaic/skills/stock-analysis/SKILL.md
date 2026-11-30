---
name: alphamosaic-stock-analysis
description: Research one company or compare a small list using sourced data and clearly separated model opinions.
---

Use for an individual equity review or a bounded comparison. Inputs are one ticker, or 2–10 tickers for a comparison, plus a requested as-of date or question when supplied.

Sequence:
1. Call `provider_health`; check `framework_matrix` only if selecting an optional specialist capability.
2. Call `analyze_stock` for one ticker or `compare_stocks` for 2–10 tickers. Preserve identity, source URLs, timestamps, adjustment policy, quality labels, and missing fields.
3. For a requested multi-agent synthesis, call `research_portfolio` with the ticker(s), then poll `job_status`. Treat its provider outcomes as separate evidence records.
4. Keep sourced observations distinct from `MODEL_INFERENCE`. Do not convert narrative into prices, financial facts, or probabilities.

Use the selected provider/framework only when its status and capability match the question. Do not claim a source was queried because it is listed in the registry. Respect rate limits and return the provider's failure state without substituting a fixture.

If identity, freshness, or evidence checks fail, say what failed and return `INSUFFICIENT_EVIDENCE` / `NO_ACTION`. Historical prices may be revised; filings and financial periods are not PIT-qualified merely because they are available now.

Output: as-of time, identity, sourced facts and citations/URLs, fundamental fields and missingness, trend/factor evidence, risks and counterarguments, external service states, and data limitations. Avoid unsupported price targets or return probabilities.
