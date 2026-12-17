# AlphaMosaic

US equity research for Codex, Claude Code and OpenCode. Your agent investigates a question and explains the result. A local MCP server supplies verified daily observations, cross-sectional ranks, portfolio risk and cost-aware strategy replay.

## Use with an agent

Download [the workspace connector](https://github.com/SiriZhao/alpha-mosaic/releases/latest) and run it with uv from the directory you want to connect. The connector contains this wheel, its base dependency lock and one native Skill. The IDE starts the server on demand. No additional model account is required.

## Use the Python package

The optional `price_strength`, `filing_strength`, `earnings_core` and two buffered studies show the current basket and exclusions. Filing rules need dated SEC inputs. An explicit freeze can start a paper observation. [Research results and limitations](https://github.com/SiriZhao/alpha-mosaic/blob/v0.6.0/docs/reference/selection-study.md).

With Python 3.12 and the wheel installed, run `alphamosaic mcp serve --agent` for the ten native research tools, or `alphamosaic study AAPL,MSFT,JPM` for a local study. See the [guide](https://github.com/SiriZhao/alpha-mosaic/blob/main/docs/guide.md) for configuration and the full compatibility interface.

Historical simulations use reconstructed data. They cannot establish future returns. Research and paper evaluation only. No brokerage execution. Software is licensed under Apache-2.0. Market data is subject to its providers' terms.

[Source](https://github.com/SiriZhao/alpha-mosaic) · [中文](https://github.com/SiriZhao/alpha-mosaic/blob/main/README.zh-CN.md) · [Report a bug](https://github.com/SiriZhao/alpha-mosaic/issues/new/choose)
