# Alpha Mosaic v0.3.0-rc1 Delivery Report

**Delivery date:** 2026-12-02 Asia/Shanghai
**Target:** Agent Integration & Research Workflow
**Worktree:** `E:\CSDIY\Vibe Coding Project\AlphaMosaic\.worktrees\v0.3.0`
**Branch:** `release/v0.3.0`
**Candidate commit:** `de50d23aadee1e1aeea23f15045580fbf54df230`
**Remote:** `origin/release/v0.3.0`
**Research mode:** research and paper evaluation only, broker disabled

## 1. Historical development-line integration

The candidate worktree was created from Foundation HEAD `6a533ed0b087828e33f72af6aaed55f8579e8277`, which contains the v0.2.0 candidate base and the Foundation implementation commit `d265f5f0c690cc0266aaa680afd9664e9922960f`. The dirty root checkout remained untouched.

The Readiness worktree was audited separately. Its uncommitted MCP annotations, typed schemas, Skill frontmatter and polling fixes, MCP smoke pagination, lifecycle tests and agent contract tests were selectively applied. The Readiness temporary pytest output was not copied. No second ApplicationService, framework registry or research evidence store was introduced.

The original v0.2.0 behavior remains available through the existing service, provider, experiment and report paths. v0.3.0 adds Agent lifecycle behavior through the same ApplicationService boundary.

## 2. Final architecture and added modules

- `integrations/external_contracts.py`, `external_registry.py`, `orchestration.py`, `transport.py`, `worker.py` remain the shared external framework foundation.
- `integrations/tradingagents_cli.py` binds the official TradingAgents v1.0.1 CLI to a fixed native or audited WSL2 worker. It discovers runtime state, verifies the exact version before submission, exposes authentication presence without reading secret values, and maps task lifecycle operations.
- `integrations/tradingagents_events.py` parses protocol version 1 envelopes, sequence and timestamps, lifecycle events, tool evidence, sources, missing citations, usage, unknown additive events and exit-state combinations.
- `integrations/tradingagents_cli_worker.py` accepts only a bounded prompt and fixed runtime selection. It never evaluates caller-provided shell, path or environment input.
- `integrations/task_store.py` stores task identity, request and configuration hashes, framework version, lifecycle timestamps, result references, failures, exit codes, raw-output hashes and append-only event records in SQLite.
- `portfolio/pypfopt_adapter.py` is an optional MIT adapter for dated price inputs, covariance, minimum volatility, bounded weights and risk estimates.
- MCP exposes `agent_capabilities`, `submit_agent_research`, `agent_task_status`, `agent_task_result` and `cancel_agent_task`. The registered surface contains 37 tools.
- The five bundled Skills were updated for the corrected tool annotations, terminal states, bounded polling and Agent evidence workflow. `multi-agent-research` was added with explicit unavailable-state handling.

## 3. WSL2 and TradingAgents environment

The external proof directory records Ubuntu 24.04.5 LTS bootstrap, Node.js 26.13.1, npm 11.20.0, official TradingAgents v1.0.1 metadata and the pinned upstream commit `121265d18d467ac717f7af99cb0d669c15d2e73c`.

The current Windows session detects the WSL2 launcher and the audited `Ubuntu-24.04` name. Actual `wsl.exe` status and version probes return `E_ACCESSDENIED` with exit code `4294967295`. The TradingAgents adapter therefore reports `ADAPTER_PRESENT` and `UNAVAILABLE`, refuses submission before launching an external model call, and records `model_call=NOT_RUN`.

No OAuth flow was started, no token was read or copied, no account identifier was recorded, and no authenticated TradingAgents NVDA run exists. The earlier official npm attempt failed with `EBADPLATFORM` on native Windows before CLI execution. These states remain explicit in the report and case evidence.

## 4. TradingAgents adapter and worker evidence

The adapter accepts only a bounded research prompt and idempotency key. It starts a worker only after the exact official CLI version has been observed. The worker uses `shell=False`, a fixed command bridge, a fixed distribution allowlist, selected environment names, wall-clock and output limits, redaction, and process-group termination.

SQLite task rows are fenced as `INTERRUPTED` on service restart. A reused idempotency key returns the same task. A reused key with a different request is rejected. An interrupted or terminal task is never automatically retried, which protects against duplicate model usage after uncertain process state.

The failure-path probe created a durable task under `runtime/tradingagents-probe-2` and preserved nonzero WSL output, exit code, diagnostics, event count and raw-output hash. The task did not reach the official CLI because the WSL launcher was unavailable to the current session.

## 5. MCP and Skills acceptance

- `scripts/mcp_smoke.py` passed a real local stdio initialization, paginated tool listing and `get_system_status` call. Protocol version was `2025-11-25`, tool count was 37, broker execution was false, and remote ChatGPT remained `NOT_VERIFIED`.
- `scripts/validate_skills.py` passed all five Skills and their required tool references.
- `scripts/validate_plugin.py` passed the portable plugin manifest, local stdio configuration and all five Skills.
- MCP annotations distinguish local reads, local writes, external reads and external writes. External submission and cancellation describe possible quota or cost impact in their tool documentation.

## 6. OpenBB and SEC data evidence

The bounded acceptance probe at `reports/acceptance/20261201T104316Z/acceptance.json` returned 20 current NVDA historical bars from OpenBB V5/Nasdaq. The data is labelled `HISTORICAL`, adjustment policy `UNKNOWN`, and PIT status `RECONSTRUCTED`. Provider health is `PARTIAL` with `data_validated=false` even though the history request returned `OK`.

The three-case run at `reports/cases/20261202T002854Z/cases.json` returned 250 common observations for NVDA, SPY and QQQM. OpenBB remained `PARTIAL`, and all price evidence retained reconstructed-history limitations. No fixture was substituted for a failed provider call.

SEC EDGAR health is `NOT_CONFIGURED` because a valid contact User-Agent was not supplied. No SEC HTTP request was made, no CIK or filing facts were inferred, and no historical fact was promoted to strict PIT evidence.

## 7. QuantStats and PyPortfolioOpt

QuantStats was used on the aligned price-return series in Case B. The return basis is explicitly `PRICE`. Case B reports cumulative return, CAGR, annualized volatility, maximum drawdown, Sharpe, Sortino and the correlation matrix. It is descriptive historical analysis and does not forecast future return.

PyPortfolioOpt 1.6.0 was installed in the validation environment and called through the optional adapter in Case C. It used fixed asset order `(NVDA, SPY, QQQM)`, 250 common dates, bounds `[0.0, 0.8]`, and `REAL_RECONSTRUCTED` input. The computed weights were NVDA 0.0, SPY 0.8 and QQQM 0.2. The output retains the input hash, source URLs, covariance matrix, risk estimate and historical limitations. It is not a real-account result or a future-return forecast.

## 8. Reproducible research cases

### Case A, NVIDIA comprehensive research

Status is `PARTIAL`. OpenBB supplied 250 NVDA historical observations. SEC fundamentals were blocked by missing request identification, and TradingAgents was blocked by the WSL probe. The case retains the source URL, provider status, framework observations, missing citations boundary and `MODEL_INFERENCE` classification rule. No Agent narrative was fabricated.

### Case B, SPY / QQQM / NVDA risk research

Status is `COMPUTED`. QuantStats used 250 aligned daily price returns. The case includes cumulative return, volatility, maximum drawdown, risk-adjusted metrics and pairwise correlation. Input prices and the canonical input hash are retained in the local case directory.

### Case C, simulated portfolio research

Status is `COMPUTED`. PyPortfolioOpt performed the constrained minimum-volatility calculation on the same dated input series. The result carries `REAL_RECONSTRUCTED` evidence and all optimization assumptions.

## 9. Tests, security and build results

- The completed elevated full regression passed **502 tests** with four existing third-party `exchange_calendars`/NumPy deprecation warnings. The only later source changes were type annotations and the case-evidence source-reference correction. A final elevated full-rerun request timed out in automatic permission review, while the final source targeted regression passed 25 tests and Pyright/Ruff passed again.
- A normal-sandbox full run passed 498 tests and could not create four Windows junction fixtures. The same four junction security tests passed separately under the authorized elevated `mklink` run.
- Ruff passed for `src`, `tests` and `scripts`.
- Pyright passed with 0 errors, 0 warnings and 0 information using the repository virtual environment through `--venvpath`.
- `uv lock --check` passed after updating the project to `0.3.0rc1` and adding the optional portfolio extra.
- The secret scan passed for the reviewed text before commit. An earlier sandbox attempt to stage the report hit a temporary worktree index permission error, then staging and commit completed through the authorized Git operation.
- `pip-audit` was installed and started, but its advisory source did not return output in the current network session. The process was stopped after repeated no-output waits. No vulnerability conclusion is made from that incomplete run.
- Wheel and sdist were built from the final source as `alphamosaic-0.3.0rc1-py3-none-any.whl` and `alphamosaic-0.3.0rc1.tar.gz`.
- Final SHA-256 values are recorded in `dist/SHA256SUMS.txt`.
- Wheel SHA-256 is `ca6155b7f2f29ccde229043aea35813699582df7695099b1f56869225ba61733` and sdist SHA-256 is `1693a65dc1ffde138992b468142662394414cca64eedc12f9887de51762f3bd2`.
- A fresh Python 3.12 environment installed the wheel with resolved base dependencies. It imported `alphamosaic.__version__ == 0.3.0rc1` from site-packages and passed CLI help startup.
- `scripts/verify_wheel.py` passed from the clean wheel environment with optional OpenBB, QuantStats, Streamlit and Plotly packages absent. The offline experiment, typed cash benchmark, frozen plan, payment cases, RAW-weekly cases and reconciliation cases all completed with broker disabled.

## 10. Installation and startup

Base installation uses the project lock and keeps optional framework dependencies out of the base set.

```powershell
python -m pip install dist\alphamosaic-0.3.0rc1-py3-none-any.whl
alphamosaic doctor
alphamosaic frameworks
alphamosaic agent-capabilities
alphamosaic mcp serve
```

Optional extras are `openbb`, `analytics`, `portfolio` and `terminal`. The TradingAgents runtime is installed separately on a supported Linux or functioning WSL2 environment. The user must complete any official OAuth interaction directly. Tokens and account identifiers stay outside Alpha Mosaic evidence.

## 11. Git and workspace state

The candidate branch is `release/v0.3.0` in the isolated v0.3.0 worktree. Its source base is `6a533ed0b087828e33f72af6aaed55f8579e8277`, with Foundation commit `d265f5f0c690cc0266aaa680afd9664e9922960f` in ancestry. The root worktree remains dirty and untouched.

The reviewed source commit `de50d23aadee1e1aeea23f15045580fbf54df230` and report commits `40aec22`, `680be71` are pushed to `origin/release/v0.3.0`. No force push, tag, formal release, PR merge, PR close or branch deletion was attempted. The dirty root worktree remains untouched. Raw case evidence stays in the local delivery worktree.

## 12. Remaining blockers and next steps

- Restore WSL2 execution permission, validate the pinned TradingAgents CLI, and let the user complete official OAuth if desired. Then run one bounded NVDA request with redacted stdout/stderr and authentic NDJSON events.
- Supply an authorized SEC contact User-Agent and run a bounded NVDA companyfacts and filing check with cutoff evidence.
- Run `pip-audit` in an environment with reachable advisory services and retain its complete output.
- Re-run the final build if the source changes after `40aec22`, then verify the new remote state before any later release action.
- Keep ChatGPT remote MCP `NOT_VERIFIED` until an eligible account and authorized endpoint complete a real initialization and representative call.

The v0.3.0 candidate is usable for local MCP, provider-backed reconstructed research, durable blocked Agent tasks, QuantStats analysis and optional PyPortfolioOpt computation. External model authentication, strict SEC PIT evidence, and remote ChatGPT acceptance remain open gates.

