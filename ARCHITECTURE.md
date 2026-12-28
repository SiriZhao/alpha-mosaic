# Architecture

## Windows and historical studies

The Windows supervisor checks release digests and uses a private locked wheel environment. A child verifies the installed service, the data root and loopback health before browser opening. A per-project research home is shared with the generated IDE transport, independent of the source tree. The static example has no server.

CLI, Streamlit and all MCP profiles call one `ApplicationService`. The ordinary study reuses a verified pre-ranking snapshot. A local `sp500_archive` job uses only the pinned local historical manifests and supplement. The service owns the permitted root and validated run IDs. `enhanced/archive.py` checks sources, `signals.py` computes dated features, `allocation.py` sets weights before the next close, and `ledger.py` enforces cash settlement. `experiment.py` runs the registered comparisons and `statistics.py` computes gates. `store.py` serializes writers and seals completed reports. `report.py` provides matching scenarios and chart series. The UI does no return calculation. Independent verification is separate from simulation. `forward.py` examines metadata only. [Operations and limitations](docs/reference/archive-guide.md).

## Workspace transport

The host supplies the model. The [six native Skills](docs/agent-suite.md) share a workspace-scoped research home across Codex, Claude Code and OpenCode. The connector probes every configured catalog before writing project files. Other MCP entries and the host's global settings are left alone. Three independent stdio processes load the same wheel and locked base requirements.

```text
Codex / Claude Code / OpenCode
  Six Skills
    alphamosaic           10 tools   studies, scenarios, notes and paper signals
    alphamosaic-evidence   4 tools   local integrity checks and observation calendar
    alphamosaic-lab       14 tools   price datasets, frozen plans and experiment jobs
             |                        |
             +--- ApplicationService -+--- CLI / Streamlit
                         |
             versioned datasets, verified studies, receipts
```

The evidence server has no job manager. It cannot start a fetch, edit a note or freeze an observation. The research server and lab use separate job queues and on-disk receipts. An immutable market study is identified by its 32-hex run ID. Transferring its prices requires every member and SPY, with the original timestamps and quality labels. This yields a separate 64-hex dataset ID. An archived constituent study cannot be reclassified as a market snapshot. No market calls or additional models are needed for a local plan.

The optional portable plugin uses the original 39-tool full interface alongside the four-tool evidence server. It has seven specialist Skills. Keep this setup separate from the native connector to avoid duplicate capabilities. The full catalog also exposes optional external framework tasks. The native suite includes no external model submission tool.

## Responsibilities

- `plugins/alphamosaic/skills`: task instructions, input requirements, tool order, and evidence rules. Skills orchestrate existing tools; they do not reimplement calculations.
- `src/alphamosaic/mcp`: local stdio and authenticated Streamable HTTP transports. The MCP surface is narrow and read-only with respect to external accounts. It has no arbitrary file, shell, credential, broker-account, or order tools.
- `src/alphamosaic/core/service.py`: the single application orchestration boundary shared by CLI and MCP.
- `src/alphamosaic/core/contracts.py`: shared schemas for observations, provenance, quality, tasks, results, and integration state.
- `src/alphamosaic/providers` and `src/alphamosaic/integrations`: provider and framework adapters. Optional packages and subprocess workers isolate incompatible dependencies and upstream APIs.
- `src/alphamosaic/factors`, `backtesting`, `portfolio`, and `evaluation`: offline-capable reference computations and validation where an upstream adapter is absent, unavailable, or useful for independent comparison.
- `src/alphamosaic/reporting`: unique structured research result bundles.
- `src/alphamosaic/ui`: optional local development and inspection terminal. It is not the product's primary delivery target.

## Research evidence boundary

Financial values are sourced or null. Evidence keeps source, observation, publication/known time, as-of time, adjustment policy, license scope, and data-quality classification. Retrieved history is labeled reconstructed unless actual source evidence establishes point-in-time availability. Revised historical facts do not become PIT-qualified because the current response includes an old period.

Provider health is reported separately from research validity. Model output is `MODEL_INFERENCE`, never a market observation. Heuristic scores are not return probabilities. Fixture and mocked tests do not establish external calls or financial-data quality.

## External capability lifecycle

The integration registry distinguishes adapter presence, installation, configuration, connection, computation, and result validation. A registry entry or successful MCP initialization is discovery evidence only. Each workflow records the framework and data source it actually used. The current TradingAgents upstream interface differs from the legacy Python adapter, so that adapter is disabled for incompatible versions. Optional commercial services remain separate from open-source projects.

See [INTEGRATIONS.md](docs/reference/INTEGRATIONS.md) and the [2026-11-30 upstream landscape](docs/INTEGRATION_LANDSCAPE_2026-11-30.md) for decisions and observed states.

## Connection modes

- **Local stdio:** `alphamosaic mcp serve`; intended for a local MCP client.
- **Remote Streamable HTTP:** explicit bearer authentication and operator-managed TLS are required. The application binds locally by default and must not be called ChatGPT-connected until an authorized live connection is tested.

See [ChatGPT connection setup](docs/CHATGPT_CONNECTION.md). No broker connector or real trading route exists.

## 0.4.0 runtime path

CLI, the Streamlit study view and MCP use `ApplicationService.study`. A declared pool and its two benchmark histories are fetched once per run. The same cutoff and captured batches feed candidate validation, research, portfolio risk and the complete pre-ranking universe replay. The immutable local bundle includes a manifest, scan inputs, research summary and successful replay ledger. The MCP tool returns bounded study results and keeps the raw histories local. Job completion and the status of a record being retrieved are separate.

The base provider uses public Market History daily previews. Explicit alternatives retain provenance for each attempted source. The core evaluation path uses native return metrics and optional QuantStats reconciliation. External narratives cannot create market bars. See [current setup](README.md) for environment, version and licensing details.
