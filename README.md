# Alpha Mosaic

**Alpha Mosaic is an Agent-native Quantitative Research Hub.** It connects ChatGPT and compatible agents to financial data and quantitative research capabilities through reusable Skills, one unified MCP server, and focused adapters to mature projects.

Alpha Mosaic coordinates and validates specialist tools; it does not attempt to replace every data platform, optimizer, backtester, or AI research project. Its own code provides shared contracts, provenance checks, permission boundaries, offline reference calculations, and compatibility adapters. The CLI and optional local terminal are for development and inspection. The main product surface is Skills + MCP.

English | [简体中文](README.zh-CN.md)

## What it does

- Discovers which providers, frameworks, and optional capabilities are installed and configured.
- Retrieves market and fundamental evidence through supported provider adapters, including OpenBB and SEC EDGAR where configured.
- Runs bounded market scans, stock research, factor diagnostics, portfolio research, paper backtests, and forward-signal evaluation through a shared `ApplicationService`.
- Composes deterministic research with optional external research services, while keeping sourced observations separate from model opinions.
- Exposes the same application through local stdio MCP and authenticated Streamable HTTP MCP.
- Ships five portable Skills, including bounded multi-agent research, that guide an agent to call real tools and report missing data, provenance, and limitations.

Research features do not imply qualified alpha or complete historical data. Current-universe scans have survivorship limitations. Retrieved historical data may be revised and is not automatically point-in-time certified. Provider software licenses do not grant rights to redistribute provider data.

## Architecture

```text
ChatGPT / compatible agents
            |
     Alpha Mosaic Skills
            |
      Unified MCP Server
            |
     ApplicationService
    /       |           \
 registry  providers   research orchestration
            |             /      |      \
         OpenBB       QuantStats  LEAN   optional adapters
            |
contracts -> provenance / validation -> structured evidence
```

CLI and MCP call the same application service. Domain contracts do not depend on provider, CLI, or MCP internals. Integrations isolate upstream interfaces and distinguish adapter presence, installation, configuration, calls, computation, and validation. See [architecture](ARCHITECTURE.md) and the [dated integration landscape](docs/INTEGRATION_LANDSCAPE_2026-11-30.md).

## Install and start

Python 3.12 and `uv` are required.

```bash
uv sync
uv run alphamosaic doctor
uv run alphamosaic providers
uv run alphamosaic integrations
uv run alphamosaic mcp serve
```

Optional adapters are installed only when needed:

```bash
uv sync --extra openbb --extra analytics
```

For a release wheel, install the downloaded artifact with Python 3.12:

```powershell
python -m pip install .\alphamosaic-0.3.0rc1-py3-none-any.whl
alphamosaic doctor
```

Optional extras can be selected on the wheel when needed, for example
`python -m pip install ".\alphamosaic-0.3.0rc1-py3-none-any.whl[analytics,portfolio]"`.
The `openbb` extra is larger and is needed only for the OpenBB provider adapter.

The OpenBB V5 Nasdaq adapter runs in an isolated worker. Network errors remain errors; the application does not replace them with fixtures. Some provider features may require provider credentials or be subject to quotas and terms. The base install has no paid API requirement.

## Skills

| Skill | Use | Primary MCP tools |
|---|---|---|
| `market-scan` | Bounded, evidence-labelled market discovery | `provider_health`, `scan_market`, `rank_opportunities` |
| `stock-analysis` | One-stock analysis or a bounded comparison | `analyze_stock`, `compare_stocks` |
| `portfolio-research` | Multi-source research on up to five symbols | `framework_matrix`, `research_portfolio`, `job_status` |
| `strategy-evaluation` | Transparent paper-only backtest and forward-evidence review | `framework_matrix`, `run_backtest`, `evaluate_strategy`, `get_signal_history`, `get_forward_performance` |
| `multi-agent-research` | Bounded external-framework research with task lifecycle, source, usage, and disagreement checks | `agent_capabilities`, `submit_agent_research`, `agent_task_status`, `agent_task_result`, `cancel_agent_task` |

The five Skill files and the portable plugin manifest are in [`plugins/alphamosaic`](plugins/alphamosaic). Install that directory through the supported plugin or Skill loader of your MCP client. A wheel also includes the bundle under `alphamosaic/agent_package`. `python scripts/validate_skills.py` and `python scripts/validate_plugin.py` check local package structure and tool references. They do not install Skills into an account or verify a remote ChatGPT connection. The model must preserve statuses such as `NOT_CONFIGURED`, `UNAVAILABLE`, and `INSUFFICIENT_EVIDENCE` rather than manufacture a result.

## MCP tools

The server includes tools for system and provider status, framework availability, market scans, opportunity ranking, stock analysis, comparison, bounded portfolio research jobs, external Agent task submission and lifecycle, strategy evaluation, paper backtests, forward-signal history, and reports. Inspect the live schema with an MCP client; the local tool list is not a claim of ChatGPT connection.

Start stdio MCP:

```bash
uv run alphamosaic mcp serve
```

For local authenticated Streamable HTTP, configure `ALPHAMOSAIC_MCP_TOKEN` (at least 16 characters) and run:

```bash
uv run python -m alphamosaic.mcp.remote
```

The remote server requires operator-managed TLS for network deployment. Configure secrets outside the repository. MCP does not expose broker accounts, order placement, arbitrary shell execution, arbitrary file access, or credential-reading tools.

### Connect ChatGPT

ChatGPT custom MCP apps require an eligible plan/workspace, a reachable HTTPS MCP endpoint or supported Secure MCP Tunnel, authentication, and workspace permission. Local stdio is for MCP clients running on the same machine; it is not a remote ChatGPT endpoint. Alpha Mosaic has **not** been connected to a live ChatGPT workspace, so end-to-end connection status is **NOT_VERIFIED**. Follow [the connection guide](docs/CHATGPT_CONNECTION.md) and OpenAI's [current custom MCP instructions](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt).

## Research examples

Market scan:

```bash
uv run alphamosaic scan --universe-limit 10 --top 5
```

Individual research and paper evaluation:

```bash
uv run alphamosaic analyze AAPL --fundamentals
uv run alphamosaic research AAPL,MSFT --profile FAST
uv run alphamosaic backtest AAPL --strategy momentum
```

Results depend on the connected data source, available fields, and declared assumptions. A backtest is historical software evidence; it is not a forecast, live result, or real-account return.

## Integration status

- **OpenBB:** optional provider adapter; a 2026-12-02 NVDA case retrieved 250 historical bars. Provider health remained `PARTIAL`, the data was labelled `REAL_RECONSTRUCTED`, and adjustment policy was unknown. This is not PIT-certified or redistributable market data.
- **SEC EDGAR:** official filing adapter path; the current NVDA companyfacts request was not made because a contact User-Agent was not configured.
- **QuantStats:** optional performance analytics used by the local diagnostic; it does not source prices or validate a strategy.
- **QuantConnect LEAN:** isolated local CLI boundary; needs an operator-managed installation, Docker, a reviewed project, and properly licensed data. A successful invocation has not been established by this documentation.
- **TradingAgents:** the v1.0.1 CLI adapter is version-bound and requires an exact validated runtime before submission. Current WSL probing is blocked by `E_ACCESSDENIED`; OAuth and an authenticated model call were not completed.
- **Danelfin:** commercial remote MCP adapter; requires an authorized key and possibly a paid plan. It is not an open-source framework.
- **PyPortfolioOpt:** optional MIT adapter for covariance, minimum-volatility and bounded-weight research. It computed one Case C portfolio with 250 `REAL_RECONSTRUCTED` observations. That calculation is reproducible software evidence, not PIT-qualified investment research.
- Qlib, VectorBT, FinRL, and Riskfolio-Lib remain reviewed candidates, not callable Alpha Mosaic integrations in this release candidate.

Check `alphamosaic integrations` and `alphamosaic frameworks` for the current local state. A package being installed does not mean it has been called or that its results have been validated.

## Contribute

See [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md), and [the architecture guide](ARCHITECTURE.md). Before proposing an adapter, check upstream license and maintenance, data rights, supported Python/runtime interfaces, dependency isolation, and an end-to-end contract test. Keep the base install light and make network acceptance opt-in.

Issues and contributions are welcome. Please include reproducible inputs and distinguish fixture, reconstructed historical, and verified point-in-time evidence. If Alpha Mosaic is useful, consider starring the repository.

## License

Alpha Mosaic is Apache-2.0. Upstream software and retrieved data have separate licenses and terms. This project is a research tool, not investment advice or an automated trading system. It does not connect to brokerage accounts or submit orders.
