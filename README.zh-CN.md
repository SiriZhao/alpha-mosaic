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
  <a href="README.md">English</a> · <b>简体中文</b> · <a href="https://sirizhao.github.io/alpha-mosaic/">交互演示</a> · <a href="docs/guide.zh-CN.md">使用指南</a> · <a href="docs/research-walkthrough.md">研究实录</a>
</p>

**让你的 AI Agent 研究美股，再用同一份数据质疑它的结论。** AlphaMosaic 给 Codex、Claude Code 和 OpenCode 提供 [6 个原生技能和 3 个本地 MCP 服务](docs/agent-suite.md)。宿主模型提出假设、查证和解释，28 个工具负责获取日线、保存快照、核对证据和执行有成本的模拟。

不用另配模型密钥或启动常驻服务。仅限研究和纸面评估，无法连接券商或下单。宿主和数据源各自的条款与限额仍然适用。

## 接入你的 Agent

将 [0.8.0 接入包](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/alphamosaic-agent-0.8.0.pyz) 下载到可信的研究目录，核对 [SHA-256 清单](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/SHA256SUMS-0.8.0.txt)。安装 [uv](https://docs.astral.sh/uv/) 后，在该目录的终端运行一次。首次准备 Python 3.12 和锁定的依赖需要联网或完整缓存。

```sh
uv run --no-project --python 3.12 python alphamosaic-agent-0.8.0.pyz --host all
```

用 IDE 打开这个项目，核对项目级配置并新建会话。只用一个宿主时，把 `all` 换成表中的名字。

| 宿主 | 参数 | 例子 |
|---|---|---|
| Codex | `--host codex` | `$alphamosaic 比较 AAPL、MSFT 和 JPM，说明什么证据会推翻排名。` |
| Claude Code | `--host claude` | 确认项目 MCP 后输入 `/alphamosaic-risk 沿用上一份报告，解释组合的风险贡献。` |
| OpenCode | `--host opencode` | 用 `opencode mcp list` 检查连接，再要求“用 alphamosaic-review 核对旧报告，不更新行情”。 |

接入包不改全局配置。原目录重复运行可升级，追加 `--compact` 可只装原版单技能和 10 个工具，追加 `--remove` 可断开并保留研究。[接入与回退](docs/guide.zh-CN.md) · [可选便携插件](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/alphamosaic-plugin-0.8.0.zip)包含 7 个技能及 2 个服务，供已有 CLI 的兼容客户端独立选用。

## 六个技能怎样配合

| 用户意图 | 技能 | 可核对的结果 |
|---|---|---|
| 研究新标的、筛选自选池 | [alphamosaic](skills/alphamosaic/SKILL.md) | 研究编号、截止日、原股票池、证据位置 |
| 等权组合为何共同下跌 | [alphamosaic-risk](skills/alphamosaic-risk/SKILL.md) | 相关性、方差贡献、回撤和最差五日 |
| 旧论点是否仍成立 | [alphamosaic-review](skills/alphamosaic-review/SKILL.md) | 文件校验、可比性、反例和失效条件 |
| 改变成本或冻结一组试验 | [alphamosaic-lab](skills/alphamosaic-lab/SKILL.md) | 价格数据集、预设情景、每次试验的结果 |
| 历史成分策略能否跑赢标普含息指数 | [alphamosaic-archive](skills/alphamosaic-archive/SKILL.md) | SPTR、SPY、成本翻倍和剔除贡献股后的变化 |
| 前向结果到期了吗 | [alphamosaic-forward](skills/alphamosaic-forward/SKILL.md) | 纸面观察、冻结篮子、独立日历与缺口 |

三个服务分工明确。`alphamosaic` 做日常研究，`alphamosaic-evidence` 只读核验，`alphamosaic-lab` 在本地执行实验。它们共用项目研究目录，Agent 可以传递同一份报告编号，无需重抓行情。

## Windows 本机入口

下载并完整解压 [Windows 启动包](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/alphamosaic-windows-0.8.0.zip)，双击 `Windows\AlphaMosaic.cmd`。也可以在解压根目录运行以下命令。

```powershell
.\Windows\AlphaMosaic.cmd doctor
.\Windows\AlphaMosaic.cmd connect --host codex
.\Windows\AlphaMosaic.cmd
```

默认项目为 `%LOCALAPPDATA%\AlphaMosaic\Research`。要使用已有项目，请给 `connect` 和 `terminal` 传相同的 `--project` 路径。[Windows 运行说明](docs/reference/windows-launcher.md) · [离线交互示例](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/alphamosaic-research-0.8.0.html) · [版本说明](docs/releases/v0.8.0.md)

**依赖提示**　原生接入包与基础 CLI 不依赖 Pillow。Windows 可选终端等扩展的完整审计仍报告 [Pillow 已知问题](SECURITY.md)。需要基础依赖审计通过的环境请先使用接入包。

## 历史策略是否通过检验

**尚未证明长期稳定超额收益。** 对 2015–2025 年的历史成分进行含成本回放，预设的 `core_quality` 未通过。探索代表 `large_profit` 对头部贡献股敏感。已查看的历史不能再作为独立留出样本，冻结的前向日历最早于 2033 年复核。`multi_factor` 仍是普通研究默认策略。

[历史成分研究与前向规程](docs/reference/archive-guide.md)需要另行授权取得的本地档案，发行包不含受限数据。[归因方法](docs/reference/active-attribution.md) · [独立复算](docs/reference/inference.md) · [既有 SPY 选股对照](https://sirizhao.github.io/alpha-mosaic/#selection)。下面的 SPY 示例来自早期快照，与 SPTR 含息研究分开。

## 同一份行情，两种滑点假设

> 比较 AAPL、MSFT、JPM 近两年的表现。等权持有时，谁贡献的风险最多？用多因子策略对照 SPY，单边手续费 10 个基点，滑点 5 个基点。

> 沿用这份数据，把滑点翻倍。哪些样本外窗口仍能跑赢 SPY？

**每个窗口的收益都下降了，但交易成本只解释了很小一部分落后。** 五个完整窗口的复合净收益从 **6.85% 降至 6.42%**，同期 SPY 的无摩擦价格收益为 **28.04%**。两种滑点假设下，策略均只有两个窗口跑赢 SPY。

[![五个样本外窗口的收益对比。两种滑点下，策略均只在第二和第五个窗口跑赢 SPY。](docs/assets/slippage-study.svg)](docs/research-walkthrough.md)

[逐窗复核](docs/research-walkthrough.md) · [切换滑点查看影响](https://sirizhao.github.io/alpha-mosaic/) · [查看机器可读证据](https://github.com/SiriZhao/alpha-mosaic/blob/v0.8.0/docs/evidence/20261217-v050-5cea2b9b/acceptance.json)

案例使用截至 2026 年 12 月 16 日的 502 个交易日，每个窗口重新投入模拟资金。历史数据可能修订，基本面指标有缺失，公司行动和退市样本的覆盖有限。历史重放无法证明未来收益或稳定超额收益。

匿名日线默认最多 100 个交易日，滚动验证至少需要 189 日。可以在提问时要求扩展历史。受[数据源限额](https://getmarkethistory.com/docs/limits)影响，三只股票加两个基准的首次扩展请求大约需要两至三分钟。

## 验收与参与开发

[宿主验收脚本](scripts/verify_agent_hosts.py)实际检查了三款客户端的 Skill 发现和 MCP 连接，Codex 还通过原生协议完成了真实行情研究。这些协议测试没有调用付费模型，也没有验证所有模型的自动触发行为。详见[验收记录](CURRENT_STATE.md)与[待验证范围](NEXT_STEPS.md)。

- **使用**　[原生技能与服务](docs/agent-suite.md) · [配置和 CLI](docs/guide.zh-CN.md) · [发行版本](https://github.com/SiriZhao/alpha-mosaic/releases)
- **理解方法**　[架构](ARCHITECTURE.md) · [回测假设](docs/reference/BACKTEST_ASSUMPTIONS.md) · [风险指标](docs/reference/RISK_ANALYTICS.md)
- **参与开发**　[贡献指南](CONTRIBUTING.md) · [提交问题](https://github.com/SiriZhao/alpha-mosaic/issues/new/choose) · [安全报告](SECURITY.md)

软件采用 [Apache-2.0](LICENSE) 许可。行情使用和再分发须遵守各自的[数据条款](https://getmarkethistory.com/docs/terms)。仅用于研究与纸面评价。
