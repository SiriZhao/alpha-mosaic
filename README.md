<p align="center">
  <img src="docs/assets/alpha-mosaic-mark.svg" alt="AlphaMosaic · Quant research inside your agent" width="100%">
</p>

<p align="center">
  <a href="https://github.com/SiriZhao/alpha-mosaic/releases/latest"><img src="https://img.shields.io/github/v/release/SiriZhao/alpha-mosaic?color=16776c&amp;label=release" alt="Latest release"></a>
  <a href="https://github.com/SiriZhao/alpha-mosaic/actions/workflows/ci.yml"><img src="https://github.com/SiriZhao/alpha-mosaic/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI on main"></a>
  <a href="skills/alphamosaic/SKILL.md"><img src="https://img.shields.io/badge/Agent_Skill-MCP-575cc5" alt="Agent Skill + MCP"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-426080" alt="Apache 2.0"></a>
</p>

<p align="center">
  <b>English</b> · <a href="README.zh-CN.md">简体中文</a> · <a href="https://sirizhao.github.io/alpha-mosaic/">Interactive example</a> · <a href="docs/guide.md">Guide</a> · <a href="docs/research-walkthrough.md">Research notebook</a>
</p>

**Ask your agent to test an investment idea, then change one assumption.** AlphaMosaic gives Codex, Claude Code and OpenCode a shared research Skill and ten local MCP tools for US equities. The host model decides what to investigate and explains the evidence. The tools fetch daily prices, compute factors and replay strategies on the same verified snapshot.

No extra model key, brokerage connection or always-on server is needed. Your usual host and market data terms still apply.

## Connect a workspace

1. Download [the 0.6.0 connector](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.6.0/alphamosaic-agent-0.6.0.pyz) into your research folder. [Verify its SHA-256](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.6.0/SHA256SUMS-0.6.0.txt).
2. With [uv](https://docs.astral.sh/uv/) on your PATH, run this command **in that folder**.

```sh
uv run --no-project --python 3.12 python alphamosaic-agent-0.6.0.pyz --host all
```

3. Open the folder in your IDE. Review the project configuration and start a new session.

| Host | Choose just this host | Start a conversation |
|---|---|---|
| Codex | `--host codex` | `$alphamosaic` in a trusted project |
| Claude Code | `--host claude` | `/alphamosaic` after accepting the project MCP |
| OpenCode | `--host opencode` | Ask to use `alphamosaic`. Check with `opencode mcp list`. |

The connector stages the Skill and a locked Python environment, leaving global IDE settings alone. The host starts the tools when needed. [Install from source, configure providers or disconnect](docs/guide.md).

## How often did the strategy beat SPY?

Use the [selection explorer](https://sirizhao.github.io/alpha-mosaic/#selection) or [download its offline copy](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.6.0/alphamosaic-research-0.6.0.html). Change the historical universe, start year, cost and selection rule. The display pairs compound returns with drawdowns and counts of 63-session wins. None of the 96 primary comparisons cleared the historical screen. The exploratory rule and shifted starts are reported separately.

On the original [five-window sample](docs/reference/selection-snapshot.csv), the filing and momentum rule returned 42.32% net against 28.04% for SPY. Omitting the last window leaves 14.17% against 21.45%.

Version 0.6 adds price and dated 10-K rankings, two turnover controls, plus an optional 63-session paper observation for a locked basket. The default remains `multi_factor`. [Run a comparison](docs/guide.md#stock-selection) · [Methods and results](docs/reference/selection-study.md) · [Release notes](docs/releases/v0.6.0.md)

## One question, two cost assumptions

> Compare AAPL, MSFT and JPM over two years. Which stock contributes the most risk at equal weights? Test a multi-factor strategy against SPY with a 10 bp fee and 5 bp slippage per side.

> Keep the same data and double slippage. In which out-of-sample windows did the strategy still beat SPY?

**The higher cost hurt every window. The larger problem was the strategy.** Across the five complete windows, simulated net return fell from **6.85% to 6.42%**. SPY returned **28.04%** on a frictionless price basis. The strategy beat SPY in only two windows under either assumption.

[![Five matched windows comparing baseline, higher slippage and SPY. The strategy led in windows two and five.](docs/assets/slippage-study.svg)](docs/research-walkthrough.md)

[Inspect the study](docs/research-walkthrough.md) · [Change the assumption](https://sirizhao.github.io/alpha-mosaic/) · [Read the recorded checks](docs/evidence/20261217-v050-5cea2b9b/acceptance.json)

The 502-session history ends December 16, 2026. Each test window starts with fresh cash. Reconstructed prices, missing fundamentals, corporate actions and survivorship limit the conclusion. Historical simulations do not establish future returns or alpha.

## How the agent works

| In conversation | Local tools | What stays available |
|---|---|---|
| Find candidates or compare a watchlist | `research_start` · `research_status` · `cancel_queued_job` | Job receipt, cutoff and original universe |
| Challenge a ranking or inspect risk | `research_evidence` | Overview, stock, portfolio, strategy or source details with evidence pointers |
| Change strategy, fees or slippage | `research_scenario` | Matched comparisons using the original data, without another price request |
| Save a thesis or revisit a study | `research_note` · `research_recall` | Inference, counterargument and invalidation criteria, separate from observations |
| Review a frozen paper signal | `get_signal_history` · `evaluate_forward` · `get_forward_performance` | Eligible observations and pending outcomes |

The default anonymous preview covers up to 100 sessions. A rolling test requires 189 or more. Ask for extended history when you need it. A first request for three stocks and two benchmarks can take two to three minutes under the [provider's rate limits](https://getmarkethistory.com/docs/limits).

## Evidence and development

The [host checks](scripts/verify_agent_hosts.py) verified Skill discovery and MCP connections in all three clients. Codex also executed a public-market study through its native protocol. These checks did not invoke paid models or test automatic Skill selection. See [validation scope](CURRENT_STATE.md) and [open questions](NEXT_STEPS.md).

- **Use** — [Agent Skill](skills/alphamosaic/SKILL.md) · [Configuration and CLI](docs/guide.md) · [Releases](https://github.com/SiriZhao/alpha-mosaic/releases)
- **Inspect** — [Architecture](ARCHITECTURE.md) · [Backtest assumptions](docs/reference/BACKTEST_ASSUMPTIONS.md) · [Risk metrics](docs/reference/RISK_ANALYTICS.md)
- **Contribute** — [First change](CONTRIBUTING.md) · [Issues](https://github.com/SiriZhao/alpha-mosaic/issues/new/choose) · [Security](SECURITY.md)

[Apache-2.0](LICENSE) covers the software. [Market data rights](https://getmarkethistory.com/docs/terms) remain with the respective providers. Research and paper evaluation only.
