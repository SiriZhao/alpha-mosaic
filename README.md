# AlphaMosaic 0.4.0

[简体中文](README.zh-CN.md) · [Current evidence](CURRENT_STATE.md) · [ChatGPT setup](docs/CHATGPT_CONNECTION.md)

Research US equities from a terminal, a local web workspace, or an MCP client. A single study captures daily prices, validates instruments, ranks candidates, estimates portfolio risk, and runs a costed strategy replay against SPY and QQQM. Core research needs no paid model, account or API key.

## Start here

From the checkout, use [uv](https://docs.astral.sh/uv/) with Python 3.12.

```bash
uv run --locked --no-dev alphamosaic study AAPL,MSFT,JPM
```

Open the Markdown path in `report`. The default [Market History public preview](https://getmarkethistory.com/docs/limits) supplies up to 100 daily bars. This supports ranking, risk and a short replay. The rolling evaluation needs at least 189 sessions and reports `BLOCKED` for shorter samples. To request up to two years and inspect the results locally, run the following commands. Allow about two to three minutes for five uncached series. Dated preview requests are spaced at least 31 seconds apart.

```bash
uv run --locked --no-dev alphamosaic study AAPL,MSFT,JPM --extended
uv run --locked --extra terminal alphamosaic terminal
```

Open [localhost](http://127.0.0.1:8501) and select Market Study. You can launch a new study or verify and reload a saved ID. The research view and Markdown reports use Chinese labels. JSON field names are in English.

To install a local build in a fresh Python 3.12 virtual environment, use the wheel directly.

```bash
python -m pip install ./dist/alphamosaic-0.4.0-py3-none-any.whl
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

Defaults live under `~/.alphamosaic/runtime`. Copy [alphamosaic.example.toml](alphamosaic.example.toml) to `~/.alphamosaic/config.toml` or set `ALPHAMOSAIC_CONFIG` to a TOML path. Relative paths resolve from the config file. An explicit `ALPHAMOSAIC_HOME` overrides the data directory and moves implicit config lookup to that directory. Set it to your previous absolute runtime path to reuse older reports.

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
uv run --locked --no-dev alphamosaic mcp serve
uv run --locked --no-dev alphamosaic mcp serve --http --port 8000
```

Choose one transport. Stdio is reserved for protocol traffic. HTTP requires bearer authorization at `http://127.0.0.1:8000/mcp`. Call `system_status`, submit `run_study`, poll `job_status`, then read `get_study_report` by run ID. The last 128 terminal receipts persist across sessions. Running jobs are never automatically resubmitted.

[Five Skills and the plugin](plugins/alphamosaic) are also bundled in the wheel. ChatGPT workspace discovery and authenticated invocation remain `NOT_VERIFIED`. Follow the [connection guide](docs/CHATGPT_CONNECTION.md) before attempting deployment.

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
uv build
```

For opt-in live acceptance run `uv run --no-sync python scripts/live_acceptance.py --live --home runtime/new-run` with a new directory. It retrieves public data, creates local paper records, exercises both MCP transports and stores timings and checksums. Fixture runs establish software behavior only.

See [architecture](ARCHITECTURE.md), [contributing](CONTRIBUTING.md), [security](SECURITY.md) and the [Apache-2.0 license](LICENSE). Third-party software and data retain separate terms.
