# AlphaMosaic

Investigate US equities with your own agent in Codex, Claude Code or OpenCode. Six project Skills share three local MCP servers. Research creates a study. Evidence checks saved reports and the forward calendar. Lab freezes a design and runs bounded experiments on a local dataset.

[Try a historical US stock backtest](https://sirizhao.github.io/alpha-mosaic/#stress) · [中文免安装体验](https://sirizhao.github.io/alpha-mosaic/zh/#stress) · [Copy a client-specific prompt](https://sirizhao.github.io/alpha-mosaic/#skills)

Would the rule still beat the S&P 500 if it could no longer pick NVIDIA directly? In a 2015–2025 historical replay, the annualized lead of 0.56 percentage points became a shortfall of 0.28. [Inspect the five scenarios and verify the numbers](https://github.com/SiriZhao/alpha-mosaic/blob/main/docs/reference/nvda-stress.md). The example uses saved aggregates. No sustained outperformance has been established.

## Connect a project

Download the [project connector](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/alphamosaic-agent-0.8.0.pyz) and verify [SHA-256](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/SHA256SUMS-0.8.0.txt). In a trusted research directory with [uv](https://docs.astral.sh/uv/) installed, run this command.

```sh
uv run --no-project --python 3.12 python alphamosaic-agent-0.8.0.pyz --host all
```

Choose `--host codex`, `--host claude` or `--host opencode` to connect one client. First setup needs network access or a populated dependency cache. The host supplies the model. The connector does not change global trust. Review the generated configuration before opening a new session. Repeat the command with `--compact` for one Skill and ten tools or `--remove` to disconnect while keeping studies.

The [Windows bundle](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/alphamosaic-windows-0.8.0.zip) also includes a launcher and an optional local terminal. In the terminal, open **Agent 工作台** to verify an existing study, copy a client-specific prompt or register a price dataset. Review the [security notes](https://github.com/SiriZhao/alpha-mosaic/blob/v0.8.0/SECURITY.md) before installing optional dependencies.

## Use the CLI

With this wheel installed on Python 3.12, run `alphamosaic doctor` or `alphamosaic study AAPL,MSFT,JPM`. A study may fetch third-party market data. Use `alphamosaic verify-study RUN_ID` to check a saved run offline. The three native services are available via `alphamosaic mcp serve --profile agent`, `--profile evidence` and `--profile lab`. The [portable plugin](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/alphamosaic-plugin-0.8.0.zip) uses the full compatibility interface and the evidence server.

Historical constituent research requires separately sourced, licensed inputs. Reconstructed results carry revision, survivorship and corporate action risks. No demonstrated persistent outperformance. Research and paper evaluation only. No brokerage execution.

[Agent guide](https://github.com/SiriZhao/alpha-mosaic/blob/v0.8.0/docs/agent-suite.md) · [中文](https://github.com/SiriZhao/alpha-mosaic/blob/v0.8.0/README.zh-CN.md) · [Release notes](https://github.com/SiriZhao/alpha-mosaic/releases/tag/v0.8.0) · [Source](https://github.com/SiriZhao/alpha-mosaic) · [Apache-2.0](https://github.com/SiriZhao/alpha-mosaic/blob/v0.8.0/LICENSE)
