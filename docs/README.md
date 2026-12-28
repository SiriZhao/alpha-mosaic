# AlphaMosaic documentation

[Connect an agent](guide.md) · [中文接入与开发指南](guide.zh-CN.md) · [Interactive study](https://sirizhao.github.io/alpha-mosaic/)

## Follow the evidence

- [历史成分股选股检验](reference/selection-study.md) covers dated 10-Ks, market comparisons, sensitivities and data limitations. [Original protocol](reference/selection-protocol.md) · [Five windows](reference/selection-snapshot.csv) · [Main comparisons](reference/selection-summary.csv) · [Exploration](reference/selection-sensitivity.csv) · [Turnover](reference/selection-buffer.csv)
- [What changed when we doubled slippage?](research-walkthrough.md) follows one study from a user question to five matched test windows.
- [Six native Skills and three MCP servers](agent-suite.md) cover stock research, portfolio risk, evidence, historical constituents, local experiments and forward checks.
- [Windows launcher](reference/windows-launcher.md) · [Historical archive and holdout](reference/archive-guide.md) · [Reproducibility](reference/inference.md)
- [Architecture](../ARCHITECTURE.md) maps all MCP profiles and the CLI to one application service.
- [Validation](../CURRENT_STATE.md) distinguishes real client protocol checks, model-assisted analysis and offline fixtures.

## Research reference

| Topic | Reference |
|---|---|
| Input provenance | [Data model](reference/DATA_MODEL.md) and [provider integrations](reference/INTEGRATIONS.md) |
| Signal construction | [Strategies](reference/STRATEGY_GUIDE.md) and [research methodology](reference/RESEARCH_METHODOLOGY.md) |
| Comparability | [Risk metrics](reference/RISK_ANALYTICS.md), [replay assumptions](reference/BACKTEST_ASSUMPTIONS.md) and [dividend accounting](DIVIDEND_PAYMENT_ACCOUNTING_DESIGN.md) |
| Development | [Contributing](../CONTRIBUTING.md), [testing](reference/TESTING.md) and [security](../SECURITY.md) |

The [release notes](releases/v0.8.0.md) describe the current connector. Earlier [engineering reports](https://github.com/SiriZhao/alpha-mosaic/tree/v0.6.0/docs/archive) and [evidence](evidence/) describe their original revisions and may use previous commands or paths.
