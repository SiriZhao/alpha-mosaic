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
  <a href="README.md">English</a> · <b>简体中文</b> · <a href="https://sirizhao.github.io/alpha-mosaic/">交互演示</a> · <a href="docs/guide.zh-CN.md">使用指南</a> · <a href="docs/research-walkthrough.md">研究实录</a>
</p>

**把投资假设交给你的 Agent 检验，再改一个条件，看看结论是否成立。** AlphaMosaic 为 Codex、Claude Code 和 OpenCode 提供一个原生 Skill 和十个本地 MCP 工具。宿主模型负责提出问题、查证和解释，工具负责获取美股日线、计算因子，并在同一份行情快照上复算策略。

无需额外配置模型密钥、连接券商或维护常驻服务。宿主模型和数据源仍按各自的条款使用。

## 接入你的工作目录

1. 把 [0.6.0 接入包](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.6.0/alphamosaic-agent-0.6.0.pyz) 下载到研究目录，核对 [SHA-256 校验值](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.6.0/SHA256SUMS-0.6.0.txt)。
2. 确保终端能找到 [uv](https://docs.astral.sh/uv/)，在**这个目录**里运行一次。

```sh
uv run --no-project --python 3.12 python alphamosaic-agent-0.6.0.pyz --host all
```

3. 用 IDE 打开该目录，检查项目配置并建立新会话。

| 宿主 | 仅接入该宿主 | 使用方式 |
|---|---|---|
| Codex | `--host codex` | 在已信任的项目中输入 `$alphamosaic` |
| Claude Code | `--host claude` | 确认项目 MCP 后输入 `/alphamosaic` |
| OpenCode | `--host opencode` | 直接说“用 alphamosaic 研究”。可用 `opencode mcp list` 查看连接。 |

接入器会准备好 Skill 和锁定依赖的 Python 环境，保留 IDE 的全局设置。宿主按需启停本地工具。[查看源码接入、数据源设置和移除方法](docs/guide.zh-CN.md)。

## 有多少次跑赢 SPY？

打开[选股对照页](https://sirizhao.github.io/alpha-mosaic/#selection)，或[下载离线页面](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.6.0/alphamosaic-research-0.6.0.html)。切换历史成分池、起始年份、成本和选股规则，同时看复合年化、回撤和每 63 个交易日的胜场。首轮 96 项比较均未通过历史筛选。追加的盈利规则和错开调仓日的试验单列。

在原来三只股票的[五窗复算](docs/reference/selection-snapshot.csv)里，年报与动量策略扣费后复合收益为 42.32%，SPY 为 28.04%。去掉最后一窗，前者仅 14.17%，落后 SPY 的 21.45%。

0.6 版新增价格与 10-K 年报选股和两条减少换股的规则，可单独冻结组合做 63 个交易日的纸面观察。默认仍用 `multi_factor`。[运行选股](docs/guide.zh-CN.md#选股与前向观察) · [方法与实测](docs/reference/selection-study.md) · [版本说明](docs/releases/v0.6.0.md)

## 同一份行情，两种滑点假设

> 比较 AAPL、MSFT、JPM 近两年的表现。等权持有时，谁贡献的风险最多？用多因子策略对照 SPY，单边手续费 10 个基点，滑点 5 个基点。

> 沿用这份数据，把滑点翻倍。哪些样本外窗口仍能跑赢 SPY？

**每个窗口的收益都下降了，但交易成本只解释了很小一部分落后。** 五个完整窗口的复合净收益从 **6.85% 降至 6.42%**，同期 SPY 的无摩擦价格收益为 **28.04%**。两种滑点假设下，策略均只有两个窗口跑赢 SPY。

[![五个样本外窗口的收益对比。两种滑点下，策略均只在第二和第五个窗口跑赢 SPY。](docs/assets/slippage-study.svg)](docs/research-walkthrough.md)

[逐窗复核](docs/research-walkthrough.md) · [切换滑点查看影响](https://sirizhao.github.io/alpha-mosaic/) · [查看机器可读证据](docs/evidence/20261217-v050-5cea2b9b/acceptance.json)

案例使用截至 2026 年 12 月 16 日的 502 个交易日，每个窗口重新投入模拟资金。历史数据可能修订，基本面指标有缺失，公司行动和退市样本的覆盖有限。历史重放无法证明未来收益或稳定超额收益。

## Agent 如何研究

| 你想解决的问题 | 本地工具 | 可以复核的内容 |
|---|---|---|
| 筛选候选或对比自选股 | `research_start` · `research_status` · `cancel_queued_job` | 任务回执、截止时间、原始股票池 |
| 质疑排名或检查风险 | `research_evidence` | 概览、个股、组合、策略或来源，以及对应证据位置 |
| 更换策略、手续费或滑点 | `research_scenario` | 复用原始行情，逐窗比较基线与新情景 |
| 保存论点或跨会话复盘 | `research_note` · `research_recall` | 与行情分开保存的推断、反例和失效条件 |
| 跟踪已冻结的纸面信号 | `get_signal_history` · `evaluate_forward` · `get_forward_performance` | 到期观测与尚待验证的结果 |

匿名日线默认最多 100 个交易日，滚动验证至少需要 189 日。可以在提问时要求扩展历史。受[数据源限额](https://getmarkethistory.com/docs/limits)影响，三只股票加两个基准的首次扩展请求大约需要两至三分钟。

## 验收与参与开发

[宿主验收脚本](scripts/verify_agent_hosts.py)实际检查了三款客户端的 Skill 发现和 MCP 连接，Codex 还通过原生协议完成了真实行情研究。这些协议测试没有调用付费模型，也没有验证所有模型的自动触发行为。详见[验收记录](CURRENT_STATE.md)与[待验证范围](NEXT_STEPS.md)。

- **使用**　[原生 Skill](skills/alphamosaic/SKILL.md) · [配置和 CLI](docs/guide.zh-CN.md) · [发行版本](https://github.com/SiriZhao/alpha-mosaic/releases)
- **理解方法**　[架构](ARCHITECTURE.md) · [回测假设](docs/reference/BACKTEST_ASSUMPTIONS.md) · [风险指标](docs/reference/RISK_ANALYTICS.md)
- **参与开发**　[贡献指南](CONTRIBUTING.md) · [提交问题](https://github.com/SiriZhao/alpha-mosaic/issues/new/choose) · [安全报告](SECURITY.md)

软件采用 [Apache-2.0](LICENSE) 许可。行情使用和再分发须遵守各自的[数据条款](https://getmarkethistory.com/docs/terms)。仅用于研究与纸面评价。
