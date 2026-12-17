# Architecture

The IDE owns the model, the conversation and optional search or subagents. The native Skill in `skills/alphamosaic` selects **one workspace-scoped MCP server** in Codex, Claude Code or OpenCode. The connector packages the current wheel and locked base requirements. The host starts uv in an isolated environment without a shared application server.

The agent profile exposes ten tools. A job returns a receipt, then the agent projects small verified sections and can replay another scenario on the same input snapshot. User-requested notes are model inferences stored separately from observations. The full 39-tool interface and five older Skills remain available to existing clients. Both profiles use the same `ApplicationService`.

```text
Codex / Claude Code / OpenCode / compatible client
          |
   Alpha Mosaic Skills
          |
  Unified MCP server ---- CLI (same service boundary)
          |
   ApplicationService
    /       |        \
registry  providers  research orchestration
           |          /      |       \
        OpenBB     QuantStats  LEAN  optional adapters
           |
 shared contracts -> provenance checks -> validation -> reports
```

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
