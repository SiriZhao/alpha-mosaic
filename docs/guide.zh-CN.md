# 接入、配置与开发手册

[返回首页](../README.zh-CN.md) · [English](guide.md) · [免安装体验回测](https://sirizhao.github.io/alpha-mosaic/zh/#stress) · [选客户端并复制提问](https://sirizhao.github.io/alpha-mosaic/zh/#skills)

[6 个技能和 3 个服务](agent-suite.md) · [Windows 终端](reference/windows-launcher.md) · [历史档案、对照与前向验证](reference/archive-guide.md) · [可选依赖公告](../SECURITY.md)

## 把 Skill 和 MCP 接到工作目录

准备好 [uv](https://docs.astral.sh/uv/)，进入想让 Agent 做研究的目录。在下面两种方式中任选一种，把路径换成下载的接入包或源码所在位置。

```bash
uv run --no-project --python 3.12 python /path/to/alphamosaic-agent-0.8.0.pyz --host all
```

```bash
uv run --no-project --script /path/to/alpha-mosaic/install.py --host all
```

也可以在本仓库根目录执行 `uv run --no-project --script install.py --host all --project ../research`，然后用 IDE 打开 `../research`。只需要一个宿主时改成 `--host codex`、`--host claude` 或 `--host opencode`。首次接入会下载 Python 3.12 和锁定的基础依赖并试启动工具进程。此后由宿主启动和释放 stdio 进程。接入包和源码都可移走，保留 uv 和它的本地缓存即可。

| 宿主 | Skill 路径 | MCP 配置 | 首次使用 |
|---|---|---|---|
| [Codex](https://developers.openai.com/codex/mcp/) | `.agents/skills/alphamosaic*` | `.codex/config.toml` | 在已信任项目的新会话中输入 `$alphamosaic` |
| [Claude Code](https://code.claude.com/docs/en/mcp) | `.claude/skills/alphamosaic*` | `.mcp.json` | 确认项目 MCP 后输入 `/alphamosaic` |
| [OpenCode](https://opencode.ai/docs/skills/) | 共用 `.agents/skills/alphamosaic*` | `opencode.json` 或已有的 `opencode.jsonc` | 直接要求使用 alphamosaic，`opencode mcp list` 查看连接 |

默认接入 6 个技能和 3 个服务。可追加 `--compact` 只保留原生研究技能与 10 个工具，切换模式将同步更新同一项目的已接入宿主。独立接入包默认连接全部宿主，Windows 的 `connect` 默认只连接 Codex。接入器只调整指定项目，保留已有的其他服务与注释。配置含本机绝对路径，请勿跨机器复制或提交。重复执行可升级，追加 `--remove` 可移除选定的接入项，保留研究数据。OpenCode 会依据已有配置或本机主版本选择格式，也支持 `--opencode-version 1` 和 [版本 2](https://opencode.ai/docs/mcp-servers/)。

## 从一段对话开始

> 比较 AAPL、MSFT、JPM 的强弱，指出哪只股票对等权组合风险贡献最大。用最近两年的日线检查策略扣费后能否跑赢 SPY，列出样本外反证。

> 只用刚才那份行情，把单边滑点从 5 个基点提高到 10 个基点。结论有变化吗？

> 保存我的研究论点、最有力的反例和失效条件。下次复盘时先找回这份报告。

首次请求用 `research_start`，长任务用 `research_status` 续查。`research_evidence` 按需给出概览、个股、组合、策略、来源及 JSON 定位。情景追问用 `research_scenario` 固定原始股票池和截止日，避免重新请求行情。对话可以使用宿主原有的检索与子 Agent 能力核查财报、公告及因果解释。宿主生成的笔记始终为 `MODEL_INFERENCE`，与行情和排名分开保存。只有用户明确要求才冻结前向观察。

同一工作目录的三个宿主可以共享历史。接入输出的 `research_home` 指向 `~/.alphamosaic/ide/workspaces/<标识>/research`。用 `research_recall` 查最近八份通过校验的报告或按编号读取笔记。不同项目分开保存。移动工作目录会改变标识。旧 CLI 的配置与运行目录见下文。

默认匿名日线最多 100 个交易日，不足 189 日时滚动分析显示 `BLOCKED`。要求滚动验证时，Skill 会选用扩展历史。三个标的加两个基准首次约需两至三分钟，具体取决于缓存和[数据源限额](https://getmarkethistory.com/docs/limits)。

## 开发与兼容入口（可选）

```bash
uv run --locked --no-dev alphamosaic study AAPL,MSFT,JPM
```

打开输出中 `report` 指向的中文 Markdown。默认使用 [Market History](https://getmarkethistory.com/docs/limits) 的匿名日线预览，最多 100 个交易日。此时短期重放可用，滚动验证因不足 189 日显示 `BLOCKED`。追加 `--extended` 可请求最多两年日线，首次加载三只股票和两只基准约需两到三分钟。每条未缓存的带日期请求间隔至少 31 秒。

```bash
uv run --locked --no-dev alphamosaic study AAPL,MSFT,JPM --extended --freeze
uv run --locked --no-dev alphamosaic study-report RUN_ID
uv run --locked --extra terminal alphamosaic terminal
```

把 `RUN_ID` 换成上次返回的编号。终端位于 [本机 8501 端口](http://127.0.0.1:8501)，进入「市场研究」后可新建研究或读取已有编号。`--freeze` 仅冻结证据充分、有方向且没有冲突的观察信号。使用 `forward-status` 查看编号，再用 `forward-evaluate SIGNAL_ID` 观察后续交易日。没有新收盘价时返回 `PENDING`。

### 用同一份报告比较策略

```bash
uv run --locked --no-dev alphamosaic study-scenario RUN_ID --strategy diversified_tilt
uv run --locked --no-dev alphamosaic study-scenario RUN_ID --strategy diversified_tilt --fee-bps 10 --slippage-bps 20
```

这里的 `RUN_ID` 是已保存的研究编号。命令先校验文件，再按原股票池、截止时间和行情离线回放，不写入原报告，也不冻结信号。也可通过 MCP 的 `research_scenario` 进行同样的比较。默认策略仍为 `multi_factor`。新候选 `diversified_tilt` 以等权为基础，按中期走势、短期反转和下行风险有限调整权重。

在 `scenario.walk_forward` 下查看 `benchmark_consistency` 的同窗胜负及 `same_universe_control` 的同池买入持有对照。负的 `strategy_minus_passive` 表示当期主动规则跑输了同成本被动持有。少于 20 个 63 日窗口时仅报告描述性结果。详见[方法、实测与限制](reference/quant-study.md)。

### 选股与前向观察

```bash
uv run --locked --no-dev alphamosaic study AAPL,MSFT,JPM --extended --strategy price_strength --full
uv run --locked --no-dev alphamosaic study AAPL,MSFT,JPM --extended --strategy filing_strength --full
uv run --locked --no-dev alphamosaic study-scenario RUN_ID --strategy earnings_core
```

至少提供两只股票、126 个对齐交易日，另留出后续成交日期。`price_strength` 按剔除最近 21 个交易日的价格动量排序。`filing_strength` 加入按总资产缩放的净利润及变化额。探索规则 `earnings_core` 要求连续两年盈利，较低一年的美元利润占一半权重。后两项依赖原始 10-K。采集前在本机将 `ALPHAMOSAIC_SEC_USER_AGENT` 设为真实姓名和联系邮箱。用第二条命令的研究编号执行第三条，只有价格的存档无法离线补齐年报。查看 `selection.ranked`、`excluded`、`weights` 和成交状态。扫描用的 `--top` 单独控制精研名单。

要减少换股，选用 `--strategy filing_strength_buffer` 或 `--strategy earnings_core_buffer`。优先保留上次目标中仍符合条件、排名在本次名额 1.5 倍以内的股票（向上取整），空位按本期排名补齐。每个独立回放窗口重新开始。小股票池中，合格的旧目标可能全部保留。与同名无缓冲版本比较 `delta.turnover`、交易成本、收益和回撤，用 `selection.buffer` 查上期目标及本次实际保留的代码。

要跟踪这五种选股规则的组合，可在新研究时显式加 `--freeze`。用 `alphamosaic study-forward RUN_ID` 查首个开盘和第 63 个收盘的日期。届时在相同股票池再运行一次扩展研究，执行 `alphamosaic study-forward RUN_ID --followup-run-id LATER_ID`。两份报告都要通过完整性验证。未到期收益保留为空。结果按可分股买入持有、双边扣费，与同池等权和 SPY 比较，单次观察不能证明超额能力。MCP 通过 `research_evidence` 的 `selection` 和 `forward` 分区读取，后者可带 `followup_run_id`。见[研究设计、费用与缺口](reference/selection-study.md)。

### 本地安装包

也可在 Python 3.12 虚拟环境里安装本地构建产物。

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
```

## 读懂研究结果

- `study` 不带代码时使用当前美股样本。样本受数据目录覆盖和幸存者偏差影响，无法代表全市场。指定股票池时最多 10 只，研究前 1 至 5 名。回测使用排名前声明的整个池，缺失标的会阻止组合评价。
- 基础排名按动量、相对强度、趋势、流动性、波动率和最大回撤加权。缺失因子不计分，分母固定。扩展研究分还纳入 QQQM 相对强度、质量、价值、增长。覆盖不足显示 `PARTIAL`。分数没有收益概率含义。
- 组合风险显示最近 63 个交易日的等权协方差、方差贡献、回撤及五日压力窗口。策略使用独立规则和仓位，默认多因子按动量、趋势和低波动分配，交易成本单独计入。滚动验证每折用 126 个交易日预热、63 个交易日检验，重新初始化现金，未满一折的尾部不计入。
- `COMPLETED` 表示计算执行成功。每项数据质量、基准覆盖和策略证据另行标注。价格重放是事后取得的历史数据，复权、分红和退市覆盖可能不完整。没有经验证的超额收益，也没有真实交易。
- `study.md` 和 `study.json` 提供研究结果，`report.json` 保存原始快照，`replay.json` 在成功回放后提供事件明细。`study-report` 验证清单和 SHA-256。数据和含原始行情的文件仅限有权使用的本地环境。[数据条款](https://getmarkethistory.com/docs/terms)

## 配置与可选集成

默认目录为 `~/.alphamosaic/runtime`。可将 [示例配置](../alphamosaic.example.toml) 复制到 `~/.alphamosaic/config.toml`，或通过 `ALPHAMOSAIC_CONFIG` 指向文件。显式配置的相对目录基于 TOML 所在路径。设置 `ALPHAMOSAIC_HOME` 后，隐式配置文件为该目录内的 `config.toml`，环境变量优先。已有旧版报告可把此变量设为原 `runtime` 的绝对路径。

| 设置 | 用途 |
|---|---|
| `ALPHAMOSAIC_SOURCE` | 默认 `market_history`。长历史使用 `market_history_extended`。仅在有相应数据权限时使用 `yahoo`、`auto`（Yahoo 失败后整段切换至 Market History）或 `openbb`。 |
| `ALPHAMOSAIC_TIMEOUT`、`ALPHAMOSAIC_CACHE_TTL` | 每次 HTTP 请求默认 8 秒，缓存默认 900 秒。缓存过期或校验失败会重新取数。 |
| `ALPHAMOSAIC_SEC_USER_AGENT` | 按 [SEC 要求](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data) 设置本人姓名和真实联系邮箱。用 `analyze AAPL --fundamentals` 或设置 `ALPHAMOSAIC_FUNDAMENTALS=true`。缺失的估值字段保留为空。 |
| `DANELFIN_API_KEY` | 自备 [Danelfin](https://mcp.danelfin.com/docs/en) 授权。仅按需运行增强研究，外部调用可能消耗配额。 |
| `ALPHAMOSAIC_MCP_TOKEN` | 本地 HTTP 服务使用的随机 ASCII 认证值，至少 16 个字符，保存在仓库之外。 |

`FAST` 不发起外部模型请求。`BALANCED` 和 `DEEP` 可调用已配置的可选研究适配器。独立的 [TradingAgents 1.0.3](https://github.com/TauricResearch/TradingAgents/releases/tag/v1.0.3) 任务通过 `agent-capabilities`、`agent-submit`、`agent-task-status`、`agent-task-result` 管理。先配置上游支持的模型和数据权限。Windows 可在 Ubuntu-24.04 的 WSL 中安装 CLI，Linux 直接执行下列命令的 npm 部分。

```powershell
wsl.exe --distribution Ubuntu-24.04 --exec npm install --prefix .venv/share/alphamosaic/tradingagents --ignore-scripts --no-audit --no-fund @tauric/tradingagents@1.0.3
uv run --locked --no-dev alphamosaic agent-capabilities
```

可选依赖包 `analytics` 提供 QuantStats 对照，`portfolio` 提供 PyPortfolioOpt，`openbb` 启用隔离的 Nasdaq 适配器，`terminal` 启用本地工作台。安装软件不授予数据权限。模型观点保留为 `MODEL_INFERENCE`，不写入价格序列。

## MCP 和 Skills

```bash
uv run --locked --no-dev alphamosaic mcp serve --profile agent
uv run --locked --no-dev alphamosaic mcp serve --profile evidence
uv run --locked --no-dev alphamosaic mcp serve --profile lab
uv run --locked --no-dev alphamosaic mcp serve
uv run --locked --no-dev alphamosaic mcp serve --http --port 8000
```

每条命令启动一个服务。前三条分别是研究、只读核验和实验服务。后两条是原有 39 工具的兼容入口。核验和实验服务只支持本地 stdio。stdio 仅传协议数据。HTTP 只监听本机 `127.0.0.1:8000/mcp`，请求头需携带 Bearer 认证。在兼容接口用 `system_status` 检查状态，`run_study` 提交股票池，`job_status` 查询，`get_study_report` 按编号校验并读取结果。最近 128 个终态任务结果可跨客户端读取。服务器退出后运行中任务不自动重提。

[含 7 个技能和两个服务的便携插件](../plugins/alphamosaic) 可供兼容客户端加载。连接真实 ChatGPT 工作区还需工作区权限及可访问的认证端点，当前为 `NOT_VERIFIED`。参见[连接说明](CHATGPT_CONNECTION.md)。

## 验证与贡献

```bash
uv sync --locked --all-extras --dev
uv run --no-sync pytest -q -W error::RuntimeWarning
uv run --no-sync python scripts/mcp_smoke.py
uv lock --check
uv run --no-sync python scripts/build_release.py --output dist/v0.8.0
uv run --no-sync python scripts/build_release.py --verify dist/v0.8.0
uv run --no-sync python scripts/verify_agent_hosts.py --bundle dist/v0.8.0/alphamosaic-agent-0.8.0.pyz
```

真实验收需显式执行 `uv run --no-sync python scripts/live_acceptance.py --live --home runtime/new-run`。每次指定全新目录。验收会请求公开行情，在本机启停临时认证服务，保存纸面观察、校验结果和运行耗时。离线用例中的 `FIXTURE` 仅验证软件行为。参阅[架构](../ARCHITECTURE.md)、[贡献](../CONTRIBUTING.md)和[安全说明](../SECURITY.md)。

项目使用 [Apache-2.0](../LICENSE) 许可，第三方软件和数据分别遵循各自条款。
