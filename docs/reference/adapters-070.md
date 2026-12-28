# 0.7.0 数据服务与扩展验证

2026-12-27，Windows、Python 3.12。**真实历史归档可离线复算。Market History 和 Yahoo 的指定网络样本通过。OpenBB Nasdaq 只返回截断历史，筛选器超时。SEC 在线接口未配置，付费服务未调用。** 这些结论区分了软件存在、端点响应、数据可用与研究资格。任一项通过都不会自动授予下一项。

## 数据来源与时点

| 来源 | 安装与配置 | 实际验证 | 口径与范围 |
| --- | --- | --- | --- |
| [Market History](https://getmarkethistory.com/docs/terms) | 内置，默认公开预览，扩展范围需显式选择 | 独立联网验收通过。AAPL、MSFT、JPM、SPY、QQQM 各 100 行预览和各 501 行扩展。第二组发生限流，退避后续跑成功 | `RAW` 日线，取得时才可知。SPY、QQQM 仅作价格收益诊断。限内部研究，不随代码分发原始序列 |
| [Yahoo Finance](https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html?.intl=us&.lang=en-US) | 内置，单独指定或显式 `auto` | 独立联网验收通过。向前请求 190 个自然日的 AAPL、SPY、QQQM，重复读取命中缓存 | 图表接口的 OHLCV 复权方式为 `UNKNOWN`。取得时可知。连接成功不能证明自动访问、再利用或转授权限，使用前核实适用条款 |
| [本地行情与 SEC 归档](legacy-attribution.md) | 核心读取器，需本地合法副本 | 141 份主档和 18 份增量均通过 SHA-256，主档解析 6,557 份年报、690 个发行人，扩展档合计 7,208 份、716 个发行人 | 2014–2025 及扩展到 2026 年第三季度。历史成员、旧 CIK 表、历史 GICS、历史修订行情和财报，属于 `HISTORICAL_RECONSTRUCTED`。按调整收盘价估值，不重复计息 |
| [SEC Companyfacts](https://www.sec.gov/search-filings/edgar-application-programming-interfaces) | 内置，需合法 `ALPHAMOSAIC_SEC_USER_AGENT`，包含真实姓名或组织及电子邮件 | `NOT_CONFIGURED`，本次在线请求数为 0。解析、申报时间、异常身份和会计分类标签的本地测试通过 | [SEC 访问要求](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data)。匿名、示例或伪造身份不作在线验收。本地年报核对不代表 Companyfacts 联网已通过 |
| [OpenBB](https://github.com/OpenBB-finance/OpenBB) / [Nasdaq](https://www.nasdaq.com/legal) | `openbb-core` 2.0.1、`openbb-nasdaq` 2.0.0，独立 Python 进程，未配置平台凭据 | 2025-01-02 至 2025-12-31 的 AAPL、SPY 各返回 5 行，均为 `PARTIAL`。当前筛选器两次 `TIMEOUT`。指数仅有内部工作进程入口，未作独立验收 | 保留 12 月 24 日至 31 日的原始覆盖诊断。`UNKNOWN` 复权。SPY 交易所未给出。短行情、晚到财报都不能进入历史研究。SDK 的 Apache-2.0 软件许可不含站点数据使用授权 |
| [总回报指数与事后因子](../../src/alphamosaic/enhanced/reference.py) | 单独的本地补充档，受研究协议摘要约束 | 统一引擎核对 `^SP500TR` 的名称、币种、类型、纽约时区、正值及每个交易日。缺件或错位则阻断，不补值 | 与网上的 SPY 价格诊断和旧版 SPY 复权代理分开。因子档仅用于事后归因。缺失补充档时不声称拥有可比总回报 |

### 两个容易误判的日期

- 本地 SEC 数据是 [Financial Statement Data Sets](https://www.sec.gov/data-research/sec-markets-data/financial-statement-data-sets) 的镜像。按 [SEC 字典](https://www.sec.gov/files/financial-statement-data-sets.pdf#page=8)，报表数据日期按月末取整。归档中的 AAPL 年报期末为 2025-09-30，[原申报](https://www.sec.gov/Archives/edgar/data/320193/000032019325000079/0000320193-25-000079-index.htm) 为 09-27。不能据归档标签判断交易当日是否已知。重建取纽约申报次日零点与实际接受时间的较晚者，保留归档取得时间和 `RECONSTRUCTED` 标志。
- 两个年度请求的上游响应均自报且仅含 5 行，SDK 发送的日期范围正确，单次上限 10,000 行，应用端亦收到 5 行。单独把 SDK 超时从 10 秒延至 25 秒、工作进程超时从 40 秒延至 100 秒，筛选器仍超时。上游短报与超时的根因均未确认。
- OpenBB 2.0.0 的财务数据用 `period_ending` 对齐。修正后，2025 年行情请求附带的 AAPL 最新年报期末被识别为 **2026-09-26**。验收记录 `POST_HISTORY_PERIOD`，历史批次中的财务对象为空。即使报表期末早于请求结束日，若无真实发布时刻，也不能把当前最新值回填旧行情。当前请求仅按取得时刻记为已知。

### 限流及恢复

默认 100 行预览完成，滚动验证因样本太短保留 `BLOCKED`。501 行扩展研究后滚动验证为 `COMPUTED`。XOM、KO、UNH 的扩展任务首次遇到 429，UNH、SPY、QQQM 均保留 `RATE_LIMITED`，研究为 `DEGRADED`，没有收益值。等待冷却后重跑同一任务，取得 501 行，供应方错误清零。UNH 仍因 `DEEP_DRAWDOWN` 被排除，数据恢复与投资风控分别记载。任务完成时扫描仍为 `PARTIAL`。

[公开行情适配器](../../src/alphamosaic/providers/market.py) 将扩展队列和 HTTP 请求分开，按冷却时间等待，保留进度与重试状态。手动换源或 `auto` 仅能替换整条序列，不能拿不同来源填补单日缺口。失败项与实际命中源一起保留。OpenBB 的 Nasdaq SDK 可将连接失败包装为空结果，[工作进程](../../src/alphamosaic/integrations/openbb_worker.py) 会识别包装警告中的限流、超时、DNS、证书和连接错误，无法判断时保留 `UNAVAILABLE`。错误只输出固定分类，不回传 URL 参数、Cookie 或响应正文。单次验收遇到限流或网络阻断即停止后续请求。

## 离线计算

可选包在独立锁定环境验证。固定 AAPL、MSFT、JPM 的 2025 年 250 个连续调整收盘价，共 249 个日收益。未以本次样本择优选股。

| 适配器 | 版本与许可 | 计算和独立核对 | 结论 |
| --- | --- | --- | --- |
| [QuantStats](https://github.com/ranaroussi/quantstats) | 0.0.86，Apache-2.0，`analytics` | 每只股票核对复合收益、年化、最大回撤、波动率、Sharpe、Sortino。与 NumPy 的 18 个值绝对差均在 `1e-10` 内 | `PASSED`。年化 252，零无风险利率。适配器内部使用等间隔工作日索引，只验证序列统计，不验证真实日历或现金事件 |
| [PyPortfolioOpt](https://github.com/robertmartin8/PyPortfolioOpt) | 1.6.0，MIT，`portfolio` | 经 `ApplicationService` 算长仓最小波动，单股上限 60%。样本协方差乘 252、权重和、上下界、组合风险、方差不高于等权五项通过 | `PASSED`。固定输入的估计年化波动约 21.0340%。描述性样本检查，无预测或配置建议 |
| 本地模拟账本 | 内置，无经纪接口 | [逐日账本和事件核验](legacy-attribution.md) 与旧版回放独立对账 | 仅研究，未核实成交与清算。缺少统一的原始开盘价和派付日 |

在修复前，故障注入的 NaN 价格会让优化器输出 `COMPUTED` 和单股权重 100%。布尔值与无穷值也能越过入口校验。现已在调用选装库前拒绝异常价格、错误日期及不可行上下界，求解后复核预算和有限性。此项为单独标注的 `NEGATIVE_TEST_SYNTHETIC`，没有与真实行情合并。

## 其他声明的集成

下表仅描述本次隔离环境。没有推断其他工作区、WSL 内部环境或用户账户的状态。真实账户、付费调用、模型调用和交易均未执行。

| 项目 | 本机探测或配置 | 请求、范围及许可限制 |
| --- | --- | --- |
| QuantConnect LEAN | 有本地适配器，未检测到 `docker` 或 `lean` 可执行文件 | `BLOCKED`。未启动引擎，需独立项目和获授权数据。引擎软件许可不含云服务或数据 |
| TradingAgents | 检测到 WSL 命令，未在当前 PATH 检测到 CLI，隔离环境未安装同名 Python 包 | 旧 Python 适配器 `UNSUPPORTED`，独立 CLI 未发任务。框架列表的先决条件探测不能证明 WSL 内运行成功。模型及数据使用受各自条款约束 |
| Danelfin | 有 MCP 适配器，隔离验收禁止读取其密钥 | `NOT_RUN`。订阅及调用配额依账号另定，不尝试开通 |
| AI Hedge Fund | 未安装，无已验证研究适配器 | `EXPERIMENTAL`，无请求。模型和数据供应商分别授权 |
| VectorBT | 未安装，无启用的适配器 | `EXPERIMENTAL`，未运行。未作许可准入 |
| FinRL、FinRL-X | 两个 Python 包均未安装 | 前者 `EXPERIMENTAL`，后者按注册表为 `BLOCKED`。未验证上游可用性或授权 |
| Backtrader | 未安装，无激活适配器 | 注册表标记 `LICENSE_BLOCKED`，本次未引入 GPL 组件 |
| FINVIZ、TradingView、TIKR、Seeking Alpha | 四者均仅作服务登记，未启用受支持的数据接口 | 均为 `UNSUPPORTED`，未请求、未登录、未抓取。商业服务权限需另行核实 |

## 复测入口

在独立环境和新输出目录下运行 [验收脚本](../../scripts/adapter_acceptance.py)。`INPUT` 是本地只读行情与年报根目录，`CACHE` 位于归档之外。用源码安装时可直接执行模块。安装 wheel 时可在已安装该 wheel 的环境中运行同版本 `scripts/adapter_acceptance.py` 文件。无需把原始数据放入软件包。

```text
python -m scripts.adapter_acceptance INPUT --cache CACHE
python -m scripts.adapter_acceptance INPUT --cache CACHE --live-openbb
```

第一条完全离线。第二条仅适用于明确拥有所需访问权限的环境，附加 OpenBB/Nasdaq 请求，不访问 Yahoo、Market History 或 SEC 在线接口。每次自动新建 `runtime/adapter-acceptance/<id>/acceptance.json` 所在目录，显式 `--output` 必须指向未占用路径。数值核对不通过退出 1，已请求的联网验收不完整退出 2。可选包缺失保留 `NOT_INSTALLED` 或 `NOT_RUN`，请以 JSON 分项状态为准。

`tests/test_public_market.py` 的两项联网验收仅在隔离环境显式设置 `ALPHAMOSAIC_LIVE_MARKET=1` 后运行。曾独立通过 2 项。离线执行不会重复发起网络请求。本轮适配器、归档及数据链定向集为 98 项通过、2 项显式联网跳过。

- [适配器测试](../../tests/test_adapter_acceptance.py) 覆盖超时、DNS、TLS、403、429、伪空数据、脱敏、字段对齐、错证券、错币种、截断行情、晚到财报和非有限价格。
- [公开行情测试](../../tests/test_public_market.py) 覆盖缺失字段、异常 OHLCV、交易日、换源、过期、并发缓存、损坏与限流恢复。[数据链测试](../../tests/test_data_quality_chain.py) 覆盖未来信息、跨基准错位和旧报告缺少新字段的恢复。
- [任务生命周期](../../tests/test_job_lifecycle.py)、[工作流](../../tests/test_research_workflow.py) 及 [研究恢复](../../tests/test_research_reconciliation.py) 单独检查排队、取消、进程中断与并发排斥。上述故障注入属于本地验证，不能充当外部真实服务的可用性证明。
