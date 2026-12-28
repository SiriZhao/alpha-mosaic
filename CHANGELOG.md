# Changelog

## 0.8.0 - 2026-12-28

- Install six native Skills and three project-scoped MCP servers in Codex, Claude Code and OpenCode. The 28 tools have distinct names. Keep the original single-server setup with `--compact`.
- Verify complete reports and compare matched studies in a read-only process. Transfer a completed market snapshot to a versioned price dataset, then run bounded local trials with an independent job queue.
- Ship a separate portable plugin with seven specialist Skills, the 39-tool compatibility server and the evidence server. Update the bilingual project site, offline example, guides and release checks.
- Include the Windows launcher and the historical constituent study from the local 0.7.0 build. Historical data are distributed separately by their providers. No strategy qualified for promotion. See the [release and dependency notes](docs/releases/v0.8.0.md).

## 0.7.0 - 2026-12-27 · local build

- Added the Windows launcher, verified offline restart, project-scoped desktop/IDE data, browser acceptance and explicit version checks. The same locked wheel is included in the connector.
- Added offline historical constituent studies with SPTR and SPY, a continuous costed book, four registered strategy families, annual and window tables, independent audit tools, calendar checks and resumable reports. The default remains multi_factor.
- Exposed saved scenarios, progress, cooperative cancellation and recovery via the same application service. Improved 100-day guidance, truncated-provider handling, invalid portfolio input rejection and five-window scenario comparisons.
- Retained the limitations on revised data and future observation. No rule established persistent alpha. The 0.6.0 release remains separate.

## 0.6.0 - 2026-12-18

- Added optional price, 10-K and profitability rankings alongside diversified tilts. Kept the multi-factor default. Exposed selection evidence in CLI, MCP, local reports and the terminal.
- Added two optional rank buffers to reduce turnover. Scenario comparisons now include turnover differences.
- Added a verified 63-session prospective paper basket, paired SPY comparisons and a passive same-universe control. Missing inputs and incomplete observations remain explicit.
- Published the historical member study, sensitivity tables, checksummed input manifests and a bilingual offline explorer. No tested rule established persistent outperformance.

## 0.5.0 - 2026-12-17

- Published bilingual guides and a five-window study comparing two slippage assumptions against SPY. Archived older engineering reports separately and removed local identifiers from historical evidence in the public tree.

- Added one native research Skill and project-scoped MCP configuration for Codex, Claude Code and OpenCode. A portable connector carries the wheel, locked dependencies and Skill resources.
- Added a ten-tool host-model profile with asynchronous research, verified evidence sections, local scenario comparisons and persistent inference notes. No external model is invoked by these tools.
- Retained the full MCP profile, optional terminal and legacy integration package. Added real client discovery and live Codex protocol probes.

## 0.4.0 - 2026-12-17

- Added a keyless daily price path, explicit extended preview, per-source caching, evidence-preserving failover and stricter SEC filing alignment.
- Added single-snapshot studies across CLI, local terminal and MCP. Reports include portfolio risk, costed replay, rolling windows, per-file checksums and optional prospective paper signals.
- Corrected missing-factor scoring, multi-factor allocations, weekly reconstructed decisions, benchmark alignment, forward entry timing and isolated-worker startup. Base analytics now run without QuantStats.
- Added persistent local MCP job receipts, authenticated Streamable HTTP lifecycle handling, TradingAgents 1.0.3 and external task safeguards.
- Added an opt-in live acceptance runner for clean installations. See CURRENT_STATE.md for measured scope.

## 0.3.0-rc1 - 2026-12-03

- Added a TradingAgents v1.0.1 CLI adapter on the shared External Agent Foundation, including bounded task submission, durable SQLite task state and version-aware NDJSON evidence parsing. The WSL2 probe is blocked by `E_ACCESSDENIED`, so no authenticated TradingAgents call is claimed.
- Connected external framework discovery, submission, status, result and cancellation through the existing ApplicationService and MCP server. The local MCP surface now exposes 37 tools and keeps broker capabilities disabled.
- Added the `multi-agent-research` Skill and updated the four existing Skills for current schemas, evidence statuses and bounded asynchronous polling.
- Added an optional PyPortfolioOpt adapter and reproduced a constrained Case C calculation using 250 `REAL_RECONSTRUCTED` observations. QuantStats also computed Case B return statistics on reconstructed price history.
- Recorded an OpenBB/Nasdaq NVDA query with 250 historical bars. Provider health remained `PARTIAL`; SEC EDGAR was not called because the contact User-Agent was not configured.
- Local Windows/Python 3.12 acceptance on 2026-12-03 passed 502 pytest tests, Ruff, Pyright, `uv lock --check`, and the 37-tool MCP smoke. Four third-party `exchange_calendars`/NumPy deprecation warnings remain. Dependency advisory scanning has not produced a result in the restricted network environment.
- Remote ChatGPT MCP, WSL2 worker execution, TradingAgents OAuth and a real Agent call remain unverified. Research and paper evaluation only; broker access and order submission remain disabled.

## 0.2.0 Release Candidate - 2026-11-30

- Repositioned the product as an Agent-native Quantitative Research Hub with Skills and unified MCP as the primary surface; retained existing research/replay capabilities and the optional local terminal.
- Updated four Skills, bilingual READMEs, integration/architecture guidance, and a ChatGPT connection guide with explicit `NOT_VERIFIED` boundaries.
- Added a validator that checks Skill tool references against the MCP server; switched the bundled example to local stdio.
- Separated package-installed status from live provider calls and made the legacy TradingAgents adapter fail closed for incompatible upstream versions.
- Retained the current Windows, Linux, and macOS core-platform CI matrix and the useful main-only brand asset.
- Added an optional `run_backtest(compare_analytics=true)` path through ApplicationService and MCP; PaperReplay accounting is compared against QuantStats with independent Alpha Mosaic reference metrics.
- Local acceptance: 478 tests passed with RuntimeWarnings treated as errors; core quantitative coverage is 90.7% (82.5% overall); Ruff and Pyright passed; local 32-tool MCP smoke passed; fresh 0.2.0 wheel install and doctor passed. Four third-party deprecation warnings remain. Hosted CI, ChatGPT remote connection, and live provider workflow are not verified.

## Opt-in RAW weekly price features — 2026-10-26

Added typed split-only completed-week price inputs, bounded dependencies, per-signal evidence and sealed schema4 CSV. Reports and terminal expose price-vs-portfolio accounting and readable share-unit/split tables. Default RAW refusal, passive benchmark truthfulness and legacy records remain. Eight reproducible service records retain failures;434 full tests, final independent12, clean base-wheel32MCP and actual browser gates passed locally. Full objective and real-data acceptance remain incomplete.

## Explicit interrupted-plan reconciliation — 2026-10-26

Added append-only dispatch fencing, separate original/recovered/unresolved attempt evidence, idempotent interrupted reconciliation and bounded late-response snapshots without replay or invented process exit. CLI, asynchronous MCP and nonblocking terminal actions share ApplicationService; corrupt computed reports preserve a truthful saved audit. Repaired three semantic evidence contradictions beyond hash integrity and verified real owned-parent termination/lease release. Current local397-test/package/browser evidence is source-specific; full Renaissance acceptance and real-data qualification remain incomplete.

## Dividend accounting and frozen dispatch — 2026-10-25

Ordinary dividends now freeze earned ex-date rights as non-spendable receivables and transfer them to cash under the explicit sourced post-pay-date simulation rule. Independent FIFO/claim/NAV reconciliation, schema3 exports, legacy preservation and model-aware comparisons are verified. Model/missing/mixed actions and unqualified dated signals cannot supply observed research values. Fixed research workers now require a unique pending canonical call under the global execution lease, refusing duplicates, terminal plans, unknown/unsealed artifacts and original-path redirects. Independent reviews and original failing counterexamples are retained. Explicit interrupted-plan reconciliation and full platform acceptance remain incomplete.

## Continued Renaissance implementation — 2026-10-25

Added actual complete-calendar-week strategies and separate52-period analysis, independently reconciled FIFO closed/open matches and additive asset P&L, bounded frozen-plan execution/audit/critic workflow, per-home OS experiment leases, bounded MCP jobs and real terminal plan/weekly actions. Fixed extreme finite moments/OLS/inverse volatility, split-derived input validation, missing-session holding periods, hidden weekly parameter overrides, late RAW action qualification, corrupt completion counters, writable-home module shadowing, junction redirection and installed-package Git identity. All prior finalized evidence remains preserved; the full platform goal is still active.

## Renaissance research milestone — 2026-10-24

Recovered prior isolated worktrees. Added immutable dataset snapshots and explicit quality policies, causal audited paper events/cash/positions/split revisions, execution costs and constraints, fixed baseline strategies, independent return analytics and chronological validation, holdout review audit, local experiment exports/fingerprints, deterministic critic and optional Streamlit/Plotly terminal. Added independent ledger reconstruction, generated weight checks, lifecycle/corruption/failed-run/UI regressions and local profiling tools.

Fixed opening-gap buys, overlapping delayed sells, nested validation bypass, incomplete artifact verification, incompatible benchmark display, zero-variance analytics and Danelfin timeout resource cleanup. Updated vulnerable dependency floors after a real audit. All evidence grades and remaining gaps are recorded in ALPHA_MOSAIC_DELIVERY_REPORT.md; no validated alpha or full production acceptance is claimed.
