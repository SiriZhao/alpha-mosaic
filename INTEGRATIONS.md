# Integrations

Alpha Mosaic combines provider data, specialist research software, and deterministic reference
calculations behind shared evidence contracts. The current deliverable is an Agent-native hub:
Skills and MCP are primary; the local terminal is optional for development and inspection.

## Runtime integrations

| Integration | Role | Current boundary | State |
|---|---|---|---|
| OpenBB V5 / Nasdaq | Market data, universe, profile, and supported fundamentals | Isolated optional Python worker; provider data terms and quality remain separate | Installed; 2026-12-01 bounded NVDA history returned 20 `HISTORICAL` bars. Provider health remains `PARTIAL`, adjustment/PIT status is reconstructed, and no alpha is claimed. |
| SEC EDGAR | Public company filing/XBRL evidence | Official SEC endpoints; request identification/rate limits apply | Optional configured path; retrieved historical facts are not automatically PIT-certified |
| QuantStats | Return-series analytics | Optional Python API; consumes an explicitly supplied return series | Called by the deterministic diagnostic when installed; no price-data or strategy validation authority |
| QuantConnect LEAN | Event-driven backtesting | Local CLI boundary only; no cloud, brokerage, or user-supplied path MCP tool | Requires operator-managed CLI, Docker, reviewed project, and licensed data; no computation claimed here |
| TradingAgents | Multi-agent financial research | Version-bound v1.0.1 CLI adapter through a fixed native/WSL2 worker, durable tasks and NDJSON evidence | Adapter present; exact runtime validation is blocked by current WSL `E_ACCESSDENIED`, so no authenticated call is claimed |
| PyPortfolioOpt | Portfolio covariance and constrained optimization | Optional MIT adapter with fixed asset order, dates, bounds and evidence labels | `ADAPTER_PRESENT`; lock contains optional `1.6.0`, current environment has not computed a portfolio |
| Danelfin | AI scores/history via official remote MCP | Commercial service; never scraped or treated as an open-source framework | Adapter requires authorized credential and plan; absent a verified call, state remains `NOT_CONFIGURED` |
| AI Hedge Fund | Multi-agent research example | No Alpha Mosaic adapter | `EXPERIMENTAL`; overlaps with TradingAgents and needs provider/model credentials |

## Framework selection

Alpha Mosaic does not add frameworks to the base dependency set just to increase integration count.

- Use OpenBB only for supported, configured provider operations. Source terms, coverage, quota, adjustment, PIT, and data freshness are evaluated per response.
- Use QuantStats for arithmetic on a supplied return series. Its output is not a strategy endorsement.
- Use LEAN only in an explicitly configured local workspace. Data licensing and result validation remain operator responsibilities; no cloud service is started by Alpha Mosaic.
- TradingAgents submission is allowed only after exact v1.0.1 CLI validation. The current WSL launcher is observable but blocked by `E_ACCESSDENIED`; the adapter records this state and does not start a model call.
- Use PyPortfolioOpt only through the optional adapter. It computes from supplied dated prices and never promotes fixture or reconstructed input to real investment evidence.
- Keep Danelfin separate as a commercial capability. Do not represent configuration as a successful call or score validation.

Qlib, VectorBT, FinRL, Riskfolio-Lib, and Alphalens are reviewed candidates, not delivered integrations. See [the dated project and license review](docs/INTEGRATION_LANDSCAPE_2026-11-30.md) for current upstream versions, selection reasons, and evidence links.

## Status meanings

`ADAPTER_PRESENT`, `INSTALLED`, `CONFIGURED`, `CALLED`, `COMPUTED`, and `VALIDATED` are distinct milestones. `NOT_INSTALLED`, `NOT_CONFIGURED`, `UNAVAILABLE`, `ADAPTER_STALE`, and `LICENSE_BLOCKED` are not success states. Installation and local fixture tests cannot promote an integration to a live-call state.

## Research composition

The implemented live-data comparison path is OpenBB historical bars -> Alpha Mosaic identity,
chronology, and quality checks -> deterministic diagnostic -> QuantStats return metrics when the
optional package is installed. Separately, an offline check compares the same canonical replay and
cost assumptions using PaperReplay accounting, Alpha Mosaic reference analytics, and QuantStats on
one FIXTURE return series. Equal outputs verify software-path parity only; they are not market
evidence. The bounded live data call on 2026-12-01 returned 20 NVDA bars. The response is labelled
`HISTORICAL` and `RECONSTRUCTED`, with provider health still `PARTIAL`. It does not establish
point-in-time history, survivorship-free coverage, complete corporate actions, or alpha.

AI or commercial opinions may be attached only as separate, timestamped evidence and only after the actual adapter returns validated content. They cannot overwrite deterministic calculations or fill missing financial observations.

## ChatGPT

Local stdio and remote MCP are separate connection modes. ChatGPT requires its currently supported custom MCP setup and an authorized endpoint or tunnel. This repository has not been connected to a live ChatGPT workspace; status is `NOT_VERIFIED`. Follow [CHATGPT_CONNECTION.md](docs/CHATGPT_CONNECTION.md) and the [official OpenAI guide](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt).
