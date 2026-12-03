# Open-source integration landscape

**Checked:** 2026-11-30. Release tags, repository metadata, and official documentation were
reviewed on this date. Upstream versions and licensing can change; verify them before changing
pins or distributing an adapter.

Alpha Mosaic is an **Agent-native Quantitative Research Hub**. Skills and MCP are the product
surface. Upstream projects provide specialist capabilities; Alpha Mosaic owns the contracts,
provenance checks, orchestration, and research-only permission boundary. The built-in research
engine remains useful for offline operation and independent comparison.

## Selection

| Project | Latest observed release / license | Research role | Alpha Mosaic decision and verified state |
|---|---|---|---|
| [OpenBB](https://github.com/openbq-org/OpenBB) | Platform V5 `openbb-v5.0.0` (root metapackage `openbb==5.0.0`; core/provider packages use the V5 `2.0.x` line), Apache-2.0. ODP Desktop is a separate product with its own `v2.0.0` stable tag. | Provider and financial data access through provider-specific packs. | **Retain, but live access is currently blocked.** Existing optional OpenBB V5 worker and Nasdaq provider adapter. A real AAPL/SPY historical request on 2026-11-30 returned no bars; a bounded direct check of the official public endpoint returned HTTP 403. No result was used for research metrics. This package installation does not establish a connected provider. |
| [QuantStats](https://github.com/ranaroussi/quantstats) | `v0.0.86`, Apache-2.0. | Return-series analytics and performance statistics. | **Retain.** Existing optional adapter is called by the deterministic backtest diagnostic. It does not provide prices or validate the strategy. |
| [QuantConnect LEAN](https://github.com/QuantConnect/Lean) | Repository active; latest tagged GitHub release observed as `v2.4.0.1` (2017). Apache-2.0. | Event-driven backtesting and brokerage abstractions. | **Keep optional.** A local CLI boundary exists, but requires operator-installed LEAN, Docker, a reviewed project, and licensed data. It is not exposed as a user-selected file path or claimed as a successful computation. No cloud or broker service is used. |
| [TradingAgents](https://github.com/TauricResearch/TradingAgents) | `v1.0.1`, Apache-2.0, released 2026-11-25. The release provides Bun-based native runtime assets. | Multi-agent financial research and debate. | **Port required.** The existing adapter targets the older `v0.6.0` Python interface. Do not install or invoke the new runtime through that adapter; report it as stale until the new official interface has been inspected and tested. |
| [Microsoft Qlib](https://github.com/microsoft/qlib) | `v0.9.8`, MIT, released 2026-10-08. | Quantitative ML, data workflow, model and experiment tooling. | **Defer adapter.** Strong complementary research value, but its data/recorder conventions and ML dependency stack need an isolated, data-provenance-aware integration. No Qlib result is currently callable from Alpha Mosaic. |
| [VectorBT](https://github.com/polakowo/vectorbt) | `v1.2.2`, released 2026-11-28. Repository SPDX metadata is `NOASSERTION`; the tagged `LICENSE.md` identifies Apache-2.0 with Commons Clause. | Vectorized portfolio and signal research. | **Defer.** The additional Commons Clause restriction and overlap with the existing replay engine make it unsuitable for the Apache-2.0 core without a separate legal review. No VectorBT computation is currently callable. |
| [FinRL](https://github.com/AI4Finance-Foundation/FinRL) | `v0.3.8`, MIT, released 2026-03-20; repository activity continued after that release. | Reinforcement-learning research environments and examples. | **Defer.** Optional isolated research only; substantial ML dependencies, data requirements, and reproducibility costs do not justify inclusion in the base runtime. |
| [PyPortfolioOpt](https://github.com/robertmartin8/PyPortfolioOpt) | `v1.6.0`, MIT, released 2026-02-26. | Classical portfolio optimization. | **Evaluate next.** It complements the existing risk analytics, but no adapter or MCP tool is implemented or validated in this release candidate. |
| [Riskfolio-Lib](https://github.com/dcajasn/Riskfolio-Lib) | BSD-3-Clause repository metadata; no GitHub release was listed at review time. | Portfolio optimization and risk budgeting. | **Defer.** Valuable overlap with PyPortfolioOpt; compare solver behavior, dependencies, and reproducibility before choosing one adapter. |
| [Alphalens](https://github.com/quantopian/alphalens) | `v0.4.0`, Apache-2.0, released 2020-04-30; repository last pushed 2024-02-12 and is not marked archived. | Factor IC, turnover, and quantile analysis. | **Defer adapter.** The release is old and no maintained fork was selected in this review. Alpha Mosaic's factor diagnostics remain the local reference until a maintained, license-compatible implementation and its data contracts are verified. |
| [AI Hedge Fund](https://github.com/virattt/ai-hedge-fund) | `v2.7.2`, MIT, released 2026-11-09. | Example multi-agent equity research. | **Defer adapter.** Overlaps with TradingAgents and depends on external model/data providers; no stable Alpha Mosaic adapter is validated. |
| [Danelfin](https://mcp.danelfin.com/docs/en) | Commercial service; not an open-source framework. | External scores and ranking research evidence through official remote MCP. | **Keep separate and optional.** Existing adapter requires an authorized credential and plan. No credential or paid request was used for this audit. An AI score is not a return probability. |

## Integration states

Use these states consistently in CLI, MCP, Skills, and reports:

- `ADAPTER_PRESENT`: Alpha Mosaic has a boundary in source.
- `INSTALLED`: the optional package or executable is present.
- `CONFIGURED`: required local configuration exists.
- `CALLED`: the upstream interface returned a response in this process.
- `COMPUTED`: an upstream operation produced a parseable result.
- `VALIDATED`: the result passed Alpha Mosaic's independent contract and financial checks.
- `NOT_CONFIGURED`, `NOT_INSTALLED`, `UNAVAILABLE`, `LICENSE_BLOCKED`, and `ADAPTER_STALE` are explicit non-success outcomes.

Installation, connection, computation, and result validation are separate facts. No local fixture
or mocked response upgrades an upstream integration to `CALLED`, `COMPUTED`, or `VALIDATED`.

## Workflows that can currently be composed

1. **Replay plus independent analytics:** a 140-session offline software check ran the same
   deterministic replay and cost assumptions through Alpha Mosaic paper accounting, its independent
   reference analytics, and QuantStats. Both paths used the same FIXTURE dataset fingerprint;
   fill/session/config identity held, NAV difference was zero, and common metric differences were at
   floating-point precision. This verifies software-path parity only. The separate live OpenBB
   request attempted on 2026-11-30 returned no bars and the official endpoint check returned HTTP
   403, so this does not establish a live-data cross-framework workflow, PIT history, complete
   corporate actions, survivorship-free results, or alpha.
2. **Data plus multi-agent opinion:** OpenBB observations may be compared with TradingAgents and
   Danelfin outcomes only when the respective current adapters are configured and return validated
   evidence. As of this audit, TradingAgents is `ADAPTER_STALE` and Danelfin is
   `NOT_CONFIGURED` absent an authorized key; the composition therefore reports partial evidence.
3. **Local LEAN comparison:** available only after the operator installs/configures LEAN and Docker,
   supplies a reviewed local project and has rights to the input data. A successful CLI exit alone
   does not establish that the inputs or metrics are valid.

Qlib, VectorBT, FinRL, PyPortfolioOpt, and Riskfolio-Lib are candidates for later adapters, not
integrations already delivered. Choosing one requires an interface contract, pinned optional
environment, real upstream invocation, normalization tests, and separate data/license review.

The machine-readable acceptance record is archived at
[`docs/evidence/v0.2.0-cross-framework/cross-framework-quantstats.json`](evidence/v0.2.0-cross-framework/cross-framework-quantstats.json).
It records a fixture-only, offline software comparison and does not represent market research.

## Official ChatGPT connection boundary

ChatGPT custom MCP connections are available on the web for eligible Business and Enterprise/Edu
workspaces; Pro connections are limited to read/fetch permissions under the current plan rules. A
connection requires a reachable HTTPS MCP endpoint or a supported Secure MCP Tunnel, plus workspace
permission and compatible authentication. Verify the current account requirements before deployment. This repository contains local stdio
and authenticated Streamable HTTP modes; it has **not** been connected to a live ChatGPT workspace.
Therefore the ChatGPT end-to-end status remains `NOT_VERIFIED`.

The official OpenBB V5 release notes distinguish the V5 Python package line from the separate ODP Desktop release. See [OpenBB V5 releases](https://github.com/openbq-org/OpenBB/releases). For ChatGPT requirements see [OpenAI's current custom MCP connection guide](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt)
and [MCP server documentation](https://developers.openai.com/api/docs/guides/tools-connectors-mcp).
