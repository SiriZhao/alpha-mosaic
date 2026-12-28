<p align="center">
  <img src="docs/assets/alpha-mosaic-mark.svg" alt="AlphaMosaic · Quant research inside your agent" width="100%">
</p>

<p align="center">
  <a href="https://github.com/SiriZhao/alpha-mosaic/releases/latest"><img src="https://img.shields.io/github/v/release/SiriZhao/alpha-mosaic?color=16776c&amp;label=release" alt="Latest release"></a>
  <a href="https://github.com/SiriZhao/alpha-mosaic/actions/workflows/ci.yml"><img src="https://github.com/SiriZhao/alpha-mosaic/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI on main"></a>
  <a href="docs/agent-suite.md"><img src="https://img.shields.io/badge/6_Skills-3_MCP_servers-575cc5" alt="6 Skills + 3 MCP servers"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-426080" alt="Apache 2.0"></a>
</p>

<p align="center">
  <b>English</b> · <a href="README.zh-CN.md">简体中文</a> · <a href="https://sirizhao.github.io/alpha-mosaic/">Interactive example</a> · <a href="docs/guide.md">Guide</a> · <a href="docs/research-walkthrough.md">Research notebook</a>
</p>

**Ask your AI agent to research US stocks, then challenge its conclusion on the same data.** AlphaMosaic brings [six native Skills and three local MCP servers](docs/agent-suite.md) to Codex, Claude Code and OpenCode. Your host model investigates the question. The 28 tools pull daily data, preserve snapshots, check evidence and run simulations with trading costs.

No extra model key or persistent service is required. Research and paper evaluation only. No brokerage connection or order routing. Host and data provider terms and quotas apply.

## Connect your agent

Download the [0.8.0 connector](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/alphamosaic-agent-0.8.0.pyz) to a trusted research folder and check its [SHA-256 digest](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/SHA256SUMS-0.8.0.txt). With [uv](https://docs.astral.sh/uv/) installed, run this command inside the folder. Preparing Python 3.12 and the locked dependencies for the first time requires a network connection or a populated cache.

```sh
uv run --no-project --python 3.12 python alphamosaic-agent-0.8.0.pyz --host all
```

Open the project in your IDE, review the project configuration and begin a new session. Replace `all` with a single host to connect only that client.

| Host | Option | First prompt |
|---|---|---|
| Codex | `--host codex` | `$alphamosaic Compare AAPL, MSFT and JPM. What evidence would overturn the ranking?` |
| Claude Code | `--host claude` | Approve the project servers and try `/alphamosaic-risk Explain risk contributions in the previous study.` |
| OpenCode | `--host opencode` | Check `opencode mcp list`, then ask “Use alphamosaic-review to verify the last report without refreshing prices.” |

The connector leaves global settings alone. Rerun in place to upgrade. Append `--compact` to keep a single Skill with ten tools, or `--remove` to disconnect and retain research. [Setup and rollback](docs/guide.md) · [Optional portable plugin](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/alphamosaic-plugin-0.8.0.zip) with seven Skills and two servers for compatible clients with the CLI already installed.

## Choose a Skill

| Research question | Skill | Evidence to check |
|---|---|---|
| What stands out in my watchlist? | [alphamosaic](skills/alphamosaic/SKILL.md) | Run ID, cutoff, original universe and sources |
| Which holdings move together? | [alphamosaic-risk](skills/alphamosaic-risk/SKILL.md) | Equal-weight risk contributions, drawdown and worst five days |
| Does a past thesis still hold? | [alphamosaic-review](skills/alphamosaic-review/SKILL.md) | Integrity, comparable inputs, counterexamples and invalidation |
| Does a strategy survive costs? | [alphamosaic-lab](skills/alphamosaic-lab/SKILL.md) | Price dataset, frozen scenarios and all trial outcomes |
| Does a historical basket beat the total return index? | [alphamosaic-archive](skills/alphamosaic-archive/SKILL.md) | SPTR, SPY, higher costs and contributor exclusions |
| Are forward observations mature? | [alphamosaic-forward](skills/alphamosaic-forward/SKILL.md) | Paper signals, frozen baskets and the prospective calendar |

The `alphamosaic` research server, read-only `alphamosaic-evidence` server and local `alphamosaic-lab` server share the project's research home. Pass a study ID between them to reuse the original evidence without requesting fresh quotes.

## Windows launcher

Extract the complete [Windows bundle](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/alphamosaic-windows-0.8.0.zip) and open `Windows\AlphaMosaic.cmd`. From PowerShell in the extracted folder, you can also run these commands.

```powershell
.\Windows\AlphaMosaic.cmd doctor
.\Windows\AlphaMosaic.cmd connect --host codex
.\Windows\AlphaMosaic.cmd
```

The default project is `%LOCALAPPDATA%\AlphaMosaic\Research`. For an existing project, pass the same `--project` path to `connect` and `terminal`. [Windows guide](docs/reference/windows-launcher.md) · [Offline interactive examples](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/alphamosaic-research-0.8.0.html) · [Release notes](docs/releases/v0.8.0.md)

**Dependency notice**　The native connector and base CLI run without Pillow. The audit for optional dependencies including the Windows terminal flags a [known Pillow advisory](SECURITY.md). Use the base connector where a clean audit is required.

## Did the historical strategy pass?

**Persistent outperformance has not been demonstrated.** The prespecified `core_quality` rule missed its target on the 2015–2025 historical constituent replay. The exploratory `large_profit` result was sensitive to top contributors. These years have been examined. The prospective calendar permits its first review in 2033 at the earliest. Ordinary studies still default to `multi_factor`.

[Historical membership and the forward protocol](docs/reference/archive-guide.md) require separately authorized local inputs. Restricted datasets are excluded from the release. [Attribution](docs/reference/active-attribution.md) · [Independent checks](docs/reference/inference.md) · [Earlier SPY selection results](https://sirizhao.github.io/alpha-mosaic/#selection). The SPY example below uses an earlier snapshot, separate from the SPTR total return study.

## One question, two cost assumptions

> Compare AAPL, MSFT and JPM over two years. Which stock contributes the most risk at equal weights? Test a multi-factor strategy against SPY with a 10 bp fee and 5 bp slippage per side.

> Keep the same data and double slippage. In which out-of-sample windows did the strategy still beat SPY?

**The higher cost hurt every window. The larger problem was the strategy.** Across the five complete windows, simulated net return fell from **6.85% to 6.42%**. SPY returned **28.04%** on a frictionless price basis. The strategy beat SPY in only two windows under either assumption.

[![Five matched windows comparing baseline, higher slippage and SPY. The strategy led in windows two and five.](docs/assets/slippage-study.svg)](docs/research-walkthrough.md)

[Inspect the study](docs/research-walkthrough.md) · [Change the assumption](https://sirizhao.github.io/alpha-mosaic/) · [Read the recorded checks](https://github.com/SiriZhao/alpha-mosaic/blob/v0.8.0/docs/evidence/20261217-v050-5cea2b9b/acceptance.json)

The 502-session history ends December 16, 2026. Each test window starts with fresh cash. Reconstructed prices, missing fundamentals, corporate actions and survivorship limit the conclusion. Historical simulations do not establish future returns or alpha.

The default anonymous preview covers up to 100 sessions. A rolling test requires 189 or more. Ask for extended history when you need it. A first request for three stocks and two benchmarks can take two to three minutes under the [provider's rate limits](https://getmarkethistory.com/docs/limits).

## Evidence and development

The [host checks](scripts/verify_agent_hosts.py) verified Skill discovery and MCP connections in all three clients. Codex also executed a public-market study through its native protocol. These checks did not invoke paid models or test automatic Skill selection. See [validation scope](CURRENT_STATE.md) and [open questions](NEXT_STEPS.md).

- **Use** — [Agent Skills and services](docs/agent-suite.md) · [Configuration and CLI](docs/guide.md) · [Releases](https://github.com/SiriZhao/alpha-mosaic/releases)
- **Inspect** — [Architecture](ARCHITECTURE.md) · [Backtest assumptions](docs/reference/BACKTEST_ASSUMPTIONS.md) · [Risk metrics](docs/reference/RISK_ANALYTICS.md)
- **Contribute** — [First change](CONTRIBUTING.md) · [Issues](https://github.com/SiriZhao/alpha-mosaic/issues/new/choose) · [Security](SECURITY.md)

[Apache-2.0](LICENSE) covers the software. [Market data rights](https://getmarkethistory.com/docs/terms) remain with the respective providers. Research and paper evaluation only.
