<p align="center">
  <a href="README.md">English</a> · <b>简体中文</b> · <a href="https://sirizhao.github.io/alpha-mosaic/zh/#stress">免安装体验</a> · <a href="https://sirizhao.github.io/alpha-mosaic/zh/#skills">试用提示词</a> · <a href="https://github.com/SiriZhao/alpha-mosaic/releases/latest">下载</a> · <a href="docs/README.md">技术文档</a>
</p>

<a href="https://sirizhao.github.io/alpha-mosaic/zh/"><img src="docs/assets/alpha-mosaic-mark.svg" width="100%" alt="AlphaMosaic · 开源美股研究、组合风险分析与策略回测"></a>

<p align="center">
  <a href="https://github.com/SiriZhao/alpha-mosaic/releases/latest"><img src="https://img.shields.io/github/v/release/SiriZhao/alpha-mosaic?color=16776c&amp;label=release" alt="Latest release"></a>
  <a href="docs/agent-suite.md"><img src="https://img.shields.io/badge/6_Skills-3_MCP_servers-575cc5" alt="6 Skills + 3 MCP servers"></a>
  <a href="https://github.com/SiriZhao/alpha-mosaic/actions/workflows/ci.yml"><img src="https://github.com/SiriZhao/alpha-mosaic/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI on main"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-426080" alt="Apache 2.0"></a>
</p>

# AlphaMosaic · 给 AI Agent 的开源美股研究与回测工具

**如果不选英伟达，这套策略还能跑赢标普 500 吗？** 在一次 11 年的历史回放里，答案从领先 0.56 个百分点变成了落后 0.28 个百分点。标普仍包含英伟达，改变的是策略能直接买入的股票池。[亲手切换这两个情景 →](https://sirizhao.github.io/alpha-mosaic/zh/#stress)

AlphaMosaic 把自选股分析、组合风险、因子选股和滚动回测接入 **Codex、Claude Code、OpenCode**。你用自然语言提问，Agent 调用本地 Python 引擎计算。研究编号把数据快照、成本、排除项和报告串在一起。下次追问“换个假设呢”，可以沿用同一份行情。

| 想先做什么 | 从这里开始 | 需要什么 |
| --- | --- | --- |
| 看一只股票和交易成本怎样影响回测 | [浏览器互动案例](https://sirizhao.github.io/alpha-mosaic/zh/#stress) · [五个窗口对照](https://sirizhao.github.io/alpha-mosaic/zh/#replay) | 无须登录、安装或模型密钥 |
| 让 Agent 研究自己的股票池 | [下载接入包](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/alphamosaic-agent-0.8.0.pyz) · [选宿主生成命令](https://sirizhao.github.io/alpha-mosaic/zh/#connect) | uv 和已有的 Agent 客户端 |
| 习惯看图表、查回撤、导出 CSV | [Windows 启动包](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/alphamosaic-windows-0.8.0.zip) · [使用指南](docs/reference/windows-launcher.md) | uv，完整解压。先看[依赖提示](SECURITY.md) |
| 评估 MCP 架构或量化方法 | [三服务协作](docs/agent-suite.md) · [案例与数据口径](docs/reference/nvda-stress.md) · [源码](src/alphamosaic/) | 看公开结果无须行情权限 |

> 仅供研究和模拟。无券商连接、自动下单或已证实的持续超额收益。网页使用已记录的历史汇总。软件可以获取新行情，受数据源条款和可用性限制。

## 从三只自选股开始

把下面三句话依次发给已接入的 Codex。第一句会请求日线，后两句复用原研究。在 Claude Code 中把 `$` 换成 `/`，OpenCode 可直接点名技能。

> **① 选股**　$alphamosaic 用扩展历史比较 AAPL、MSFT 和 JPM。列出数据截止日、样本长度、排名依据、被排除的股票和研究编号。缺失的财报项保留为空。

> **② 看风险**　$alphamosaic-risk 沿用刚才的研究。每只投三分之一，谁对组合波动的贡献最大？最差的五个交易日有什么共同点？

> **③ 找反例**　$alphamosaic 先核验同一编号。手续费保持单边 10 个基点，把滑点从 5 个改成 10 个，比较各窗口与 SPY 的差距。不要刷新价格或冻结信号。

[看一次真实的追问过程](docs/research-walkthrough.md)　早期快照中，五窗复合净收益由 6.85% 降到 6.42%，同期 SPY 无摩擦价格收益为 28.04%。即使滑点更低，策略也只赢了两窗。每窗重新投入模拟资金，不能将这个数字当成下面 11 年连续账本的年化收益。

[![五个窗口中，策略只在第二和第五窗领先 SPY。点击切换滑点。](docs/assets/slippage-study.svg)](https://sirizhao.github.io/alpha-mosaic/zh/#replay)

## 接入你的项目

下载 [0.8.0 接入包](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/alphamosaic-agent-0.8.0.pyz)，对照 [SHA-256 清单](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/SHA256SUMS-0.8.0.txt) 核验文件。安装 [uv](https://docs.astral.sh/uv/) 后，在保存接入包的可信研究目录中执行一行。

```sh
uv run --no-project --python 3.12 python alphamosaic-agent-0.8.0.pyz --host codex
```

1. 按需换成 `--host claude`、`--host opencode` 或 `--host all`。首次准备需要网络或完整缓存。
2. 核对输出中的 `CONNECTED`、项目路径和三个服务，再打开该项目的新会话。可先问 `$alphamosaic-forward 只读查看观察日历，不联网，不写入。`
3. 如果只有 100 个交易日，请要求扩展历史。滚动检验至少需要 189 日。超时或缺数据时查排除原因，等待限流窗口结束后再开新研究。

只写项目配置。追加 `--compact` 可选单技能单服务，追加 `--remove` 断开连接并保留研究。AlphaMosaic 无需额外模型密钥，模型费用及工具结果的处理方式取决于宿主。

<details>
<summary><b>不使用 Agent，如何从 Windows 或 Python 开始？</b></summary>

完整解压 Windows 启动包，双击 `Windows\AlphaMosaic.cmd`。也可在解压目录运行以下命令，第一行检查环境，第二行打开本机终端。

```powershell
.\Windows\AlphaMosaic.cmd doctor
.\Windows\AlphaMosaic.cmd
```

从源码使用 CLI 时，在仓库根目录运行以下命令。第二行会联网并生成新编号。后续可用 `study-scenario` 调整同一研究的成本。

```sh
uv run --locked --no-dev alphamosaic doctor
uv run --locked --no-dev alphamosaic study AAPL,MSFT,JPM --extended
```

[完整 CLI 说明](docs/guide.zh-CN.md) · [基础 wheel](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/alphamosaic-0.8.0-py3-none-any.whl) · [0.8.0 离线滑点与选股示例](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/alphamosaic-research-0.8.0.html)

</details>

**安全提示**　0.8.0 的可选终端和扩展依赖审计检出 [Pillow 已知问题](SECURITY.md)。终端只在本机使用。基础 CLI 与原生 Agent 接入包不依赖 Pillow。

## AI Agent 如何交接证据

六项 Skill 负责组织研究流程。三个本地 stdio MCP 服务提供 **28 个不重名工具**，共用项目研究目录。CLI、终端和 MCP 调用同一套 [ApplicationService](src/alphamosaic/core/service.py)。宿主负责解释，价格、现金和费用由程序计算。

| MCP 服务 | 工作边界 | 关键工具与交接 |
| --- | --- | --- |
| `alphamosaic` · 10 | 日线、风险、模拟、研究记录 | `research_start` → `research_status`，先等任务完成，再使用 `run_id` |
| `alphamosaic-evidence` · 4 | 只读校验，无行情和写入工具 | `verify_study` → `compare_studies`，核对截止时间、输入摘要、代码和成本 |
| `alphamosaic-lab` · 14 | 登记快照、制定计划、独立队列执行 | `register_study_dataset` → `plan_research` → `run_research_plan` → `research_plan_report` |

两个报告输入口径不一致时，返回 `NOT_COMPARABLE` 和 `deltas: null`。一个真实的验收任务将 501 个交易日的价格快照交给实验室，对持有和趋势分别测试两档成本，四项均完成，重连后可查。只有价格的快照标为 `RECONSTRUCTED_DIAGNOSTIC`。这类实验没有自动晋级路径。

**按用途查看技能源码**　[选股](skills/alphamosaic/SKILL.md) · [风险](skills/alphamosaic-risk/SKILL.md) · [复核](skills/alphamosaic-review/SKILL.md) · [实验](skills/alphamosaic-lab/SKILL.md) · [历史成分](skills/alphamosaic-archive/SKILL.md) · [前向观察](skills/alphamosaic-forward/SKILL.md)

[可复制提示词](https://sirizhao.github.io/alpha-mosaic/zh/#skills) · [工具与参数](docs/agent-suite.md) · [架构](ARCHITECTURE.md) · [验收边界](CURRENT_STATE.md) · [单独发布的便携插件](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/alphamosaic-plugin-0.8.0.zip)包含 7 个技能、2 个服务，需要另装 CLI，避免与原生方案重复安装。

## 量化研究案例 · 去掉最大贡献股之后

2015–2025 年动态成分重建，2,766 个交易日。每次收盘后形成信号，下一收盘按复权单位重建。基础单边成本 15 bp。SPTR 指标普 500 美元总回报指数。以下为历史模拟，年化按 252 个交易日计算。

| 同期对照 | 年化复合收益 | 较 SPTR | 最大回撤 |
| --- | ---: | ---: | ---: |
| SPTR | 13.56% | — | −33.79% |
| SPY 买入持有，首次买入计费 | 13.44% | −0.12 个百分点 | −33.70% |
| 预先指定的 `core_quality` | 12.83% | −0.73 个百分点 | −33.98% |
| 探索候选 `large_profit` | 14.12% | +0.56 个百分点 | −32.74% |
| 同一候选，直接选股排除 NVDA | 13.28% | −0.28 个百分点 | −33.34% |
| 同时提高至 30 bp | 12.87% | −0.69 个百分点 | −33.39% |

**29 个挑战者均未通过全部门槛。** 探索候选只赢得 43 个完整窗口中的 25 个，家族校正 p 值 0.9642。去掉最大贡献股是事后敏感性分析。2015–2026 已见，缺乏独立时间样本。当前发行包不含受限的历史成分和价格档案。

[交互压力测试](https://sirizhao.github.io/alpha-mosaic/zh/#stress) · [可下载汇总与方法](docs/reference/nvda-stress.md) · [历史成分与前向协议](docs/reference/archive-guide.md) · [统计检验](docs/reference/inference.md) · [收益归因](docs/reference/active-attribution.md)

## 参与项目

欢迎提交能复现的反例。比如同一批股票改变调仓节奏后，增加的收益能否覆盖换手成本？请说明假设、对照、时间范围和会推翻它的结果。公开讨论请移除私人持仓、原始行情、访问凭据及本机路径。

[中文分享图](docs/assets/preview-zh.png) · [复现实验](docs/reference/TESTING.md) · [贡献指南](CONTRIBUTING.md) · [提交研究假设](https://github.com/SiriZhao/alpha-mosaic/issues/new?template=research_question.yml) · [报告问题](https://github.com/SiriZhao/alpha-mosaic/issues/new/choose) · [待验证项](NEXT_STEPS.md) · [版本记录](CHANGELOG.md)

软件采用 [Apache-2.0](LICENSE) 许可。[行情使用和再分发](https://getmarkethistory.com/docs/terms)遵循提供方条款。
