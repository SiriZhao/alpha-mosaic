<p align="center">
  <b>English</b> · <a href="README.zh-CN.md">简体中文</a> · <a href="https://sirizhao.github.io/alpha-mosaic/#stress">Interactive backtest</a> · <a href="https://sirizhao.github.io/alpha-mosaic/#skills">Prompt library</a> · <a href="https://github.com/SiriZhao/alpha-mosaic/releases/latest">Downloads</a> · <a href="docs/README.md">Documentation</a>
</p>

<a href="https://sirizhao.github.io/alpha-mosaic/"><img src="docs/assets/alpha-mosaic-mark.svg" width="100%" alt="AlphaMosaic · Open-source US stock research, portfolio risk and backtesting"></a>

<p align="center">
  <a href="https://github.com/SiriZhao/alpha-mosaic/releases/latest"><img src="https://img.shields.io/github/v/release/SiriZhao/alpha-mosaic?color=16776c&amp;label=release" alt="Latest release"></a>
  <a href="docs/agent-suite.md"><img src="https://img.shields.io/badge/6_Skills-3_MCP_servers-575cc5" alt="6 Skills + 3 MCP servers"></a>
  <a href="https://github.com/SiriZhao/alpha-mosaic/actions/workflows/ci.yml"><img src="https://github.com/SiriZhao/alpha-mosaic/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI on main"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-426080" alt="Apache 2.0"></a>
</p>

# AlphaMosaic · US stock research and backtesting for AI agents

**Would the strategy still beat the S&P 500 without NVIDIA?** In an 11-year historical replay, a lead of 0.56 percentage points a year turned into a shortfall of 0.28 points. The index kept NVIDIA. Only the strategy’s direct stock picks changed. [Try the experiment in your browser →](https://sirizhao.github.io/alpha-mosaic/#stress)

AlphaMosaic gives **Codex, Claude Code and OpenCode** a local Python engine for screening US equities, measuring portfolio risk and testing trading costs. Ask a question in plain language. Get a study ID that connects the answer to a dated snapshot, assumptions, exclusions and reports. Use that ID to challenge the result without fetching new prices.

| Start with a question | Open | What you need |
| --- | --- | --- |
| How much depends on a single stock? | [Interactive backtest](https://sirizhao.github.io/alpha-mosaic/#stress) · [Slippage simulator](https://sirizhao.github.io/alpha-mosaic/#replay) | A browser. No signup, keys or installation |
| What drives risk in my watchlist? | [Agent connector](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/alphamosaic-agent-0.8.0.pyz) · [Choose your host](https://sirizhao.github.io/alpha-mosaic/#connect) | uv and an agent client |
| Can I inspect charts and export results? | [Windows ZIP](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/alphamosaic-windows-0.8.0.zip) · [Launcher guide](docs/reference/windows-launcher.md) | uv, the extracted folder and the [dependency notice](SECURITY.md) |
| How do I audit or extend the system? | [MCP contracts](docs/agent-suite.md) · [Research case study](docs/reference/nvda-stress.md) · [Source](src/alphamosaic/) | Public summaries are available without a data subscription |

> Research and simulation only. There is no brokerage connection, order routing or demonstrated persistent alpha. The website uses recorded aggregates. New studies depend on data availability and provider terms.

## Ask three questions about the same stocks

After connecting Codex, try these in order. The first request fetches daily prices. The next two reuse the same evidence. In Claude Code, use `/` in place of `$`. In OpenCode, ask for the Skill by name.

> **Screen**　$alphamosaic Compare AAPL, MSFT and JPM using extended history. Show the cutoff, session count, ranking inputs, exclusions and study ID. Leave missing fundamentals blank.

> **Check risk**　$alphamosaic-risk Use that study. With equal dollar weights, which holding contributes the most variance? What happened on the five worst days?

> **Challenge the result**　$alphamosaic Keep the same study and a 10 bp fee per side. Increase slippage from 5 to 10 bp. Which windows still beat SPY? Do not refresh quotes or freeze a signal.

[Follow a recorded investigation.](docs/research-walkthrough.md) In an earlier snapshot, doubling slippage cut the compounded net return from 6.85% to 6.42%. SPY returned 28.04% on a frictionless price basis. Under either assumption the strategy led in just two of five windows. Each window started with fresh capital. The 11-year example below uses one continuous account.

[![Five walk-forward windows. Both cost assumptions led SPY in windows two and five only.](docs/assets/slippage-study.svg)](https://sirizhao.github.io/alpha-mosaic/#replay)

## Connect your agent

Save the [0.8.0 connector](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/alphamosaic-agent-0.8.0.pyz) in a trusted project folder and verify the [SHA-256 checksum](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/SHA256SUMS-0.8.0.txt). Install [uv](https://docs.astral.sh/uv/), then run this command in that folder.

```sh
uv run --no-project --python 3.12 python alphamosaic-agent-0.8.0.pyz --host codex
```

1. Choose `--host claude`, `--host opencode` or `--host all` as needed. First setup requires internet access or a populated dependency cache.
2. Look for `CONNECTED`, check the project path and three servers, then start a fresh session. For an offline check, ask `$alphamosaic-forward Read the observation calendar without fetching or writing anything.`
3. The anonymous preview covers up to 100 sessions. A walk-forward test needs at least 189. Request extended history for that test. Check exclusions before retrying a rate-limited study.

Settings stay within the project. Append `--compact` for one Skill and ten tools or `--remove` to disconnect and retain research. AlphaMosaic needs no additional model key. Your host controls model charges and may receive tool results.

<details>
<summary><b>Prefer a Windows terminal or a Python CLI?</b></summary>

Extract the whole Windows ZIP and open `Windows\AlphaMosaic.cmd`. To check the environment first, run these commands in PowerShell from the extracted folder.

```powershell
.\Windows\AlphaMosaic.cmd doctor
.\Windows\AlphaMosaic.cmd
```

From a source checkout, run these commands at the repository root. The second makes a public data request. Save its run ID for a follow-up with `study-scenario`.

```sh
uv run --locked --no-dev alphamosaic doctor
uv run --locked --no-dev alphamosaic study AAPL,MSFT,JPM --extended
```

[CLI guide](docs/guide.md) · [Base wheel](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/alphamosaic-0.8.0-py3-none-any.whl) · [0.8.0 offline selection and slippage examples](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/alphamosaic-research-0.8.0.html)

</details>

**Dependency notice**　The 0.8.0 audit flags a [Pillow advisory](SECURITY.md) in optional environments including the Windows terminal. Keep the terminal on loopback. The base CLI and native agent connector do not require Pillow.

## How the agent passes evidence between tools

Six Skills describe workflows. Three local stdio servers expose **28 distinct Model Context Protocol (MCP) tools**. CLI, terminal and MCP clients share the same [ApplicationService](src/alphamosaic/core/service.py). The host interprets the evidence. The engine accounts for holdings, cash, fees and fills.

| MCP server | Responsibility | Handoff |
| --- | --- | --- |
| `alphamosaic` · 10 | Market studies, scenarios and paper observations | `research_start` → `research_status`. Poll by job ID, then use the study’s `run_id` |
| `alphamosaic-evidence` · 4 | Read-only inspection, with no quote fetch or write tools | `verify_study` → `compare_studies`. Check cutoff, input digest, code and costs |
| `alphamosaic-lab` · 14 | Dataset registration, frozen plans and a separate local queue | `register_study_dataset` → `plan_research` → `run_research_plan` → `research_plan_report` |

When two reports differ in inputs or methodology the comparison returns `NOT_COMPARABLE` and `deltas: null`. In a release check, a 501-session snapshot passed through all three servers. Buy-and-hold and trend each ran under two cost assumptions. All four outcomes survived reconnection. Price-only experiments carry the label `RECONSTRUCTED_DIAGNOSTIC` and cannot automatically promote a strategy.

**Inspect the Skills**　[Stocks](skills/alphamosaic/SKILL.md) · [Risk](skills/alphamosaic-risk/SKILL.md) · [Review](skills/alphamosaic-review/SKILL.md) · [Lab](skills/alphamosaic-lab/SKILL.md) · [Archive](skills/alphamosaic-archive/SKILL.md) · [Forward](skills/alphamosaic-forward/SKILL.md)

[Prompt library](https://sirizhao.github.io/alpha-mosaic/#skills) · [Tool reference](docs/agent-suite.md) · [Architecture](ARCHITECTURE.md) · [Validation boundaries](CURRENT_STATE.md). The separate [portable plugin](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/alphamosaic-plugin-0.8.0.zip) supplies seven Skills and two servers for compatible clients with the CLI installed. Choose one installation per workspace.

## Quant case study · What if the biggest contributor disappears?

The 2015–2025 historical constituent replay spans 2,766 sessions. Signals use information through the previous close. The engine models trades at the next adjusted close, with a baseline cost of 15 basis points per side. SPTR is the S&P 500 Total Return Index in USD. Compound annual growth rates use 252 sessions per year.

| Historical simulation | CAGR | Difference vs SPTR | Max drawdown |
| --- | ---: | ---: | ---: |
| SPTR | 13.56% | — | −33.79% |
| SPY buy-and-hold, with entry cost | 13.44% | −0.12 pp | −33.70% |
| Prespecified `core_quality` | 12.83% | −0.73 pp | −33.98% |
| Exploratory `large_profit` | 14.12% | +0.56 pp | −32.74% |
| Same rule, excluding NVDA from direct picks | 13.28% | −0.28 pp | −33.34% |
| Same exclusion, cost raised to 30 bp | 12.87% | −0.69 pp | −33.39% |

**None of the 29 challengers passed all gates.** The exploratory rule led in 25 of 43 complete windows. Its family-adjusted p-value was 0.9642. Removing the largest contributor is a retrospective sensitivity test. The full 2015–2026 period has been seen in development. Independent future evidence is pending. The release excludes restricted price and membership archives.

[Interactive stress test](https://sirizhao.github.io/alpha-mosaic/#stress) · [Downloadable results and methodology](docs/reference/nvda-stress.md) · [Archive and forward protocol](docs/reference/archive-guide.md) · [Inference](docs/reference/inference.md) · [Attribution](docs/reference/active-attribution.md)

## Help test a claim

Can a slower rebalance rule save enough turnover to preserve the signal? Bring a hypothesis, a baseline, a time period and a result that would disprove it. Keep private holdings, provider data, credentials and local paths out of public issues.

[Testing](docs/reference/TESTING.md) · [Share image](docs/assets/preview.png) · [Contributing](CONTRIBUTING.md) · [Propose a research test](https://github.com/SiriZhao/alpha-mosaic/issues/new?template=research_question.yml) · [Report a problem](https://github.com/SiriZhao/alpha-mosaic/issues/new/choose) · [Open questions](NEXT_STEPS.md) · [Changelog](CHANGELOG.md)

[Apache-2.0](LICENSE) covers the software. Market data use and redistribution follow the respective [provider terms](https://getmarkethistory.com/docs/terms).
