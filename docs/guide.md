# Connection and developer guide

[Overview](../README.md) · [中文](guide.zh-CN.md) · [Try a backtest](https://sirizhao.github.io/alpha-mosaic/#stress) · [Copy a prompt for your client](https://sirizhao.github.io/alpha-mosaic/#skills)

[Six Skills and three project servers](agent-suite.md) · [Windows launcher](reference/windows-launcher.md) · [Constituent archive](reference/archive-guide.md) · [Optional dependency advisory](../SECURITY.md)

## Connect a workspace

With [uv](https://docs.astral.sh/uv/) available, run **one** command from the folder you want to open in your IDE. Substitute the path to the release connector or source checkout.

```bash
uv run --no-project --python 3.12 python /path/to/alphamosaic-agent-0.8.0.pyz --host all
```

```bash
uv run --no-project --script /path/to/alpha-mosaic/install.py --host all
```

From this repository, `uv run --no-project --script install.py --project ../research` connects all three hosts to a new or existing research folder. Choose `--host codex`, `--host claude` or `--host opencode` to connect just one. The connector stages the bundled wheel and locked base dependencies in a private cache and probes all three local servers. Keep uv available. The original archive or checkout can be moved afterwards.

| Host | Project Skill | Local server | Getting started |
|---|---|---|---|
| [Codex](https://developers.openai.com/codex/mcp/) | `.agents/skills/alphamosaic*` | `.codex/config.toml` | Open a trusted project in a new session and use `$alphamosaic` |
| [Claude Code](https://code.claude.com/docs/en/mcp) | `.claude/skills/alphamosaic*` | `.mcp.json` | Approve project MCP and use `/alphamosaic` |
| [OpenCode](https://opencode.ai/docs/skills/) | Shared `.agents/skills/alphamosaic*` | `opencode.json` or existing `opencode.jsonc` | Ask for alphamosaic and check `opencode mcp list` |

The default connection installs six Skills and three servers. For only the original ten research tools use `--compact`. Switching mode updates all hosts already connected to that workspace. The standalone connector defaults to all hosts. The Windows `connect` command defaults to Codex. Project settings contain local absolute paths. Keep them out of shared commits. Reconnect to upgrade or append `--remove` to disconnect and retain research. Existing unrelated servers and comments survive updates. OpenCode format follows existing settings or the local major version. Override with `--opencode-version 1` or [version 2](https://opencode.ai/docs/mcp-servers/).

## Try a conversation

> Compare AAPL, MSFT and JPM. Which name contributes the most risk to an equal-weight portfolio? Use two years of data to check the after-cost strategy against SPY and challenge it out of sample.

> Double one-way slippage from 5 to 10 basis points on that same snapshot. How does the conclusion change?

> Save the case, the strongest counterargument and an observable invalidation condition. Recall it next time.

The main Skill uses `research_start` and `research_status` for one job, then requests only relevant sections through `research_evidence`. It reuses verified inputs for `research_scenario` without fresh quotes. The host can independently check filings or news with its own search tools. Optional notes retain the `MODEL_INFERENCE` label and never feed prices or scores. Paper observation requires an explicit request.

The three hosts share a workspace-specific `research_home` under `~/.alphamosaic/ide/workspaces/<id>/research`. Use `research_recall` for the last eight verified runs or prior notes by ID. Moving a workspace changes its ID. The CLI defaults below are separate. Standard anonymous history covers up to 100 sessions. Rolling evaluation needs 189 or more. Extended requests for three stocks and two benchmarks take roughly two to three minutes on a cold cache under the [provider limits](https://getmarkethistory.com/docs/limits).

## Optional developer and compatibility entry points

```bash
uv run --locked --no-dev alphamosaic study AAPL,MSFT,JPM
```

Open the Markdown path in `report`. The default [Market History public preview](https://getmarkethistory.com/docs/limits) supplies up to 100 daily bars. This supports ranking, risk and a short replay. The rolling evaluation needs at least 189 sessions and reports `BLOCKED` for shorter samples. To request up to two years and inspect the results locally, run the following commands. Allow about two to three minutes for five uncached series. Dated preview requests are spaced at least 31 seconds apart.

```bash
uv run --locked --no-dev alphamosaic study AAPL,MSFT,JPM --extended
uv run --locked --extra terminal alphamosaic terminal
```

Open [localhost](http://127.0.0.1:8501) and select Market Study. You can launch a new study or verify and reload a saved ID. The research view and Markdown reports use Chinese labels. JSON field names are in English.

### Compare strategies on a saved study

```bash
uv run --locked --no-dev alphamosaic study-scenario RUN_ID --strategy diversified_tilt
uv run --locked --no-dev alphamosaic study-scenario RUN_ID --strategy diversified_tilt --fee-bps 10 --slippage-bps 20
```

Use a saved run ID. Both this command and MCP `research_scenario` verify and reuse the original data offline. They leave the study and forward signals unchanged. The default remains `multi_factor`. The optional `diversified_tilt` adjusts an equal-weight core using prior trend, short reversal and downside deviation. Inspect `scenario.walk_forward.benchmark_consistency` and `same_universe_control` together. Negative `strategy_minus_passive` means the active strategy trailed a buy-and-hold replay with the same costs. See the [historical study and evidence limits (Chinese)](reference/quant-study.md).

### Stock selection

```bash
uv run --locked --no-dev alphamosaic study AAPL,MSFT,JPM --extended --strategy price_strength --full
uv run --locked --no-dev alphamosaic study AAPL,MSFT,JPM --extended --strategy filing_strength --full
uv run --locked --no-dev alphamosaic study-scenario RUN_ID --strategy earnings_core
```

Use at least two stocks and 126 aligned sessions. Allow further sessions for execution. `price_strength` skips the most recent 21 sessions in its momentum calculation. `filing_strength` also ranks profitability and the change in profit, scaled by assets. The exploratory `earnings_core` requires two profitable years and gives the lower dollar profit half the weight. The last two require original 10-Ks. Set `ALPHAMOSAIC_SEC_USER_AGENT` locally to your real name and contact email before collecting filings. A saved price-only study cannot supply those facts offline. Check `selection.ranked`, `excluded`, `weights` and the replay status. The scan's `--top` controls the research shortlist separately.

To test less frequent replacement, use `--strategy filing_strength_buffer` or `--strategy earnings_core_buffer`. A prior target can stay if still eligible and ranked within 1.5 times the position count, rounded up. The remaining slots go to the highest-ranked names. The replay keeps no positions between folds. Small pools may retain every eligible incumbent. Compare `delta.turnover`, execution costs, returns and drawdowns with the corresponding rule without the buffer. See `selection.buffer` for the previous target and retained symbols.

To observe one of these five baskets prospectively, add `--freeze` to a new eligible study. Save the ID. Run `alphamosaic study-forward RUN_ID` for its entry and end sessions. After the 63rd close, run another extended study on the same stocks and use `alphamosaic study-forward RUN_ID --followup-run-id LATER_ID`. Both reports must pass integrity checks. A missing observation stays null. The result compares a fractional buy-and-hold basket after both trading costs with same-pool equal weight and SPY. It cannot certify alpha. MCP exposes `research_evidence` sections `selection` and `forward` with optional `followup_run_id` for the latter. See the [study design, costs and exclusions](reference/selection-study.md).

### Local wheel

To install a local build in a fresh Python 3.12 virtual environment, use the wheel directly.

```bash
python -m pip install ./dist/alphamosaic-0.8.0-py3-none-any.whl
alphamosaic doctor
alphamosaic analyze AAPL
alphamosaic compare AAPL,MSFT,JPM
alphamosaic scan --universe-limit 10 --top 5
alphamosaic opportunities --symbols AAPL,MSFT,JPM --top 2
alphamosaic research MSFT --profile FAST
alphamosaic portfolio MSFT,AAPL,JPM
alphamosaic backtest MSFT,AAPL,JPM --strategy multi_factor --fee-bps 10 --slippage-bps 5
alphamosaic study AAPL,MSFT,JPM --extended --freeze
alphamosaic forward-status
```

Use `alphamosaic study-report RUN_ID` for checksum-verified offline retrieval and `alphamosaic forward-evaluate SIGNAL_ID` for later observations. Freezing is opt-in. Only directional signals with supporting evidence and no conflicts are eligible. The first eligible open must follow issuance. No brokerage account, orders or real fills are involved.

## Interpreting the output

- Omit tickers for a bounded current US sample or supply 1–10 tickers. Study the top 1–5 candidates. The baseline ranks momentum, relative strength, trend, liquidity, volatility and drawdown. Missing inputs earn no points and retain their weight in the denominator. A separate research score adds QQQM, quality, growth and value. `PARTIAL` identifies incomplete evidence.
- Risk uses 63 sessions of equal-weight covariance, variance contributions, drawdown and five-session stress. Replay uses the **original universe** and independent strategy weights. A failed holding blocks that portfolio replay. Rolling evaluation uses 126-session warmups and 63-session test windows, resetting cash each fold. Tail sessions outside complete windows are reported separately.
- `COMPLETED` refers to computation. Check scan, benchmark, adjustment and sample statuses separately. Current constituents introduce survivorship bias. Reconstructed price histories may be revised and lack dividends, split adjustments or delisting coverage. Rankings are heuristic. Historical simulation does not establish alpha or future performance.
- The local bundle includes `study.md`, `study.json`, `report.md`, the complete snapshot in `report.json`, a successful replay's `replay.json` and `sha256.json`. Keep source data private under the applicable [data terms](https://getmarkethistory.com/docs/terms).

## Configuration

Defaults live under `~/.alphamosaic/runtime`. Copy [alphamosaic.example.toml](../alphamosaic.example.toml) to `~/.alphamosaic/config.toml` or set `ALPHAMOSAIC_CONFIG` to a TOML path. Relative paths resolve from the config file. An explicit `ALPHAMOSAIC_HOME` overrides the data directory and moves implicit config lookup to that directory. Set it to your previous absolute runtime path to reuse older reports.

| Environment variable | Meaning |
|---|---|
| `ALPHAMOSAIC_SOURCE` | `market_history` by default, or `market_history_extended` for long studies and replays. Use `yahoo`, `auto` (Yahoo then a separately sourced Market History series) or `openbb` only where authorized. |
| `ALPHAMOSAIC_TIMEOUT`, `ALPHAMOSAIC_CACHE_TTL` | HTTP timeout and local cache lifetime in seconds, default 8 and 900. |
| `ALPHAMOSAIC_SEC_USER_AGENT` | Actual name and contact email under [SEC guidance](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data). Select `analyze AAPL --fundamentals` or `ALPHAMOSAIC_FUNDAMENTALS=true`. Missing fields remain null. |
| `DANELFIN_API_KEY` | Your licensed [Danelfin](https://mcp.danelfin.com/docs/en) access. Enhanced research may consume external quota. |
| `ALPHAMOSAIC_MCP_TOKEN` | Random bearer value for loopback HTTP, at least 16 ASCII characters. Keep secrets outside the checkout. |

The optional extras are `analytics` for QuantStats comparisons, `portfolio` for PyPortfolioOpt, `terminal` for Streamlit and `openbb` for the isolated Nasdaq adapter. Software installation grants no market data permissions. Check provider and software status separately with `providers`, `integrations` and `frameworks`.

## MCP and external research

```bash
uv run --locked --no-dev alphamosaic mcp serve --profile agent
uv run --locked --no-dev alphamosaic mcp serve --profile evidence
uv run --locked --no-dev alphamosaic mcp serve --profile lab
uv run --locked --no-dev alphamosaic mcp serve
uv run --locked --no-dev alphamosaic mcp serve --http --port 8000
```

Each command starts one server. The three named profiles are separate catalogs. The last two commands expose the full 39-tool compatibility interface by stdio or HTTP. The lab and evidence servers support local stdio only. Stdio is reserved for protocol traffic. HTTP requires bearer authorization at `http://127.0.0.1:8000/mcp`. On the full interface call `system_status`, submit `run_study`, poll `job_status`, then read `get_study_report` by run ID. The last 128 terminal receipts persist across sessions. Running jobs are never automatically resubmitted.

[Seven portable Skills and the two-server plugin](../plugins/alphamosaic) are also bundled in the wheel. ChatGPT workspace discovery and authenticated invocation remain `NOT_VERIFIED`. Follow the [connection guide](CHATGPT_CONNECTION.md) before attempting deployment.

`FAST` skips external model calls. `BALANCED` and `DEEP` may use configured enrichments. The separate [TradingAgents 1.0.3](https://github.com/TauricResearch/TradingAgents/releases/tag/v1.0.3) task adapter supports native Linux or Windows through Ubuntu-24.04 on WSL. Install into the development environment using the command below (on Linux start at npm). Configure upstream model and data permissions before submitting a paid task.

```powershell
wsl.exe --distribution Ubuntu-24.04 --exec npm install --prefix .venv/share/alphamosaic/tradingagents --ignore-scripts --no-audit --no-fund @tauric/tradingagents@1.0.3
uv run --locked --no-dev alphamosaic agent-capabilities
```

Use `agent-submit` with an idempotency key, then `agent-task-status` and `agent-task-result`. Model opinion retains the `MODEL_INFERENCE` label.

## Validation and contributing

```bash
uv sync --locked --all-extras --dev
uv run --no-sync pytest -q -W error::RuntimeWarning
uv run --no-sync python scripts/mcp_smoke.py
uv lock --check
uv run --no-sync python scripts/build_release.py --output dist/v0.8.0
uv run --no-sync python scripts/build_release.py --verify dist/v0.8.0
uv run --no-sync python scripts/verify_agent_hosts.py --bundle dist/v0.8.0/alphamosaic-agent-0.8.0.pyz
```

For opt-in live acceptance run `uv run --no-sync python scripts/live_acceptance.py --live --home runtime/new-run` with a new directory. It retrieves public data, creates local paper records, exercises both MCP transports and stores timings and checksums. Fixture runs establish software behavior only.

See [architecture](../ARCHITECTURE.md), [contributing](../CONTRIBUTING.md), [security](../SECURITY.md) and the [Apache-2.0 license](../LICENSE). Third-party software and data retain separate terms.
