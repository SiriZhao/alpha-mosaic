# 历史成分与标普总回报研究

0.8.0 可通过 `alphamosaic-archive` 和本机终端研究历史成分。公开软件包不含市场数据和 LocalData，请使用有权访问的匹配档案。日常 `study` 的默认策略仍是 `multi_factor`。历史档案使用固定样本、统一账本和独立运行编号。所有输出只用于研究与模拟，账户接口始终关闭。

## 打开与复现

在本地交付目录使用 PowerShell，先确认版本、Python 路径、数据目录和安装包摘要。Windows 入口的 [安装与回退说明](windows-launcher.md) 解释了端口、离线缓存、升级和卸载。

```powershell
$am = '.\Windows\AlphaMosaic.cmd'
& $am doctor
& $am cli archive-runs
& $am
```

双击同一 CMD 会打开本机界面。在「历史成分研究 · S&P 500」选择已有报告，切换单边成本，勾选剔除贡献最大的股票并下载年度表。切换图表可核对净值、回撤及滚动 252 日超额。窗口里的 `FIXTURE` 专供软件测试。双击独立 HTML 只查看旧研究的静态示例。

```powershell
$am = '.\Windows\AlphaMosaic.cmd'
& $am --offline cli archive-study --full
$history = (& $am --offline cli archive-runs | ConvertFrom-Json)
$id = ($history.runs | Where-Object { $_.status -eq 'READY' -and $_.full } | Select-Object -First 1).run_id
& $am --offline cli archive-report $id --audit
& $am --offline cli archive-report $id --bp 30
& $am --offline cli archive-report $id --bp 30 --exclude-top
& $am --offline cli archive-report $id --strategy earnings_core --bp 50
```

以上档案命令从本机文件读取，不发起行情请求。`--offline` 限制安装器解析依赖，常规 `study` 仍是用户主动发起的取数命令。首次装机需 uv、Python 3.12 和依赖，缓存已准备的环境可离线重启。CLI 可直接在已安装的 Python 环境执行，以 `alphamosaic` 代替 `& $am cli`。源码构建请在独立目录运行 `uv sync --locked --all-extras --dev`。

快速档案复核包含 7 条可交易规则及 SPY、SPTR 参考序列，只展示已登记家族的子集。完整家族运行要加 `--full`，生成 41 个现金账本和 42 个相对 SPTR 的同步比较。SPY 的零摩擦序列单列，SPY_BUY 按首次买入计费。每个研究根目录同时只允许一项档案计算，遇到重复请求先查 `archive-runs`。重新提交新研究会创建新编号。

### 项目接入

```powershell
$am = '.\Windows\AlphaMosaic.cmd'
& $am connect --host codex
```

用 Codex 打开回执所列项目，新建会话，显式调用 `$alphamosaic-archive`。若使用自定义项目，要给 `connect`、`terminal` 和 `cli` 都传入相同的 `--project`。公开包没有原始档案。若已有授权档案，可在解压根目录创建 `Windows/archive.txt`，写入一行本机档案目录。独立使用 pyz 的工作区可先把 `ALPHAMOSAIC_ARCHIVE` 设为经过核验的本机绝对目录，再运行连接器。连接器只在该项目的研究数据目录登记该位置，拒绝覆盖不同的指向。不要把机器路径或行情数据提交到项目仓库。

建议在已接入的项目中提问

> $alphamosaic-archive 在同一份标普历史成分数据上，对照旧年报动量、缓冲版、large_profit、earnings_core、SPY 和标普总回报。逐年列净收益，把单边成本提高到 30 bp。剔除各自最大正贡献股后还赢吗？给我运行编号、报告和缺失证据。

工具按 `research_recall`、`verify_study`、`research_evidence(section="archive")`、`research_scenario(strategy="core_quality", fee_bps=10, slippage_bps=20, exclude_top=true)` 的顺序读取同一编号。需要新批次时用 `research_start(strategy="sp500_archive_full")`，不传股票和冻结选项，按 `research_status` 轮询到终态。轻量调用返回报告 URI、来源和年度结果，显示精度为小数点后 10 位，完整精度见账本。传统 39 工具接口使用 `run_study` 与 `get_study_report` 的 `archive_bp`、`archive_rule` 和 `exclude_top` 参数。协议调用不证明宿主会自动选用该技能。

### 中断、恢复与旧记录

- 在第二个窗口用 `& $am cli archive-runs` 查编号，`& $am cli archive-cancel $id` 发起协作取消。以 `CANCELLED`、`INTERRUPTED` 或错误终态为准。完整模式用 `& $am --offline cli archive-study --full --resume $id`。快速模式省略 `--full`。已完成的规则会验摘要后复用，未完成的目录单独保留。不同程序或模式须新开编号。用户在终端也可取消、恢复。
- 仅报告损坏时，完整恢复该编号目录或重跑新编号，禁止手改摘要。缓存校验失败时从已核验的原始输入重建，保留坏缓存供追踪。源数据指纹不符会阻断研究。历史输入不再可用时，已完成报告仍可本机校验和读取。
- 旧版日常研究应使用原来的研究根，或者将完整研究根复制到一个新建的隔离目录。在当前 PowerShell 临时设置 `$env:ALPHAMOSAIC_HOME` 指向副本，使用 `& $am cli study-report $id`。市场研究页支持查看最近报告及按 ID 校验。跨版本重算会在同一引擎重算基准和替代情景，并保留原记录。用新窗口回到默认数据根。完整旧报告与传统选股 CSV 是不同类型的证据。
- 免费预览通常只有约 100 日，126 日热身加 63 日检验至少需要 189 日。可运行 `& $am cli study AAPL,MSFT,JPM --extended`。未命中缓存的日期请求逐个间隔 31 秒。遇到 429 依服务返回的冷却时间等待，之后重提相同请求复用有效缓存。原始收盘价策略的价格回报与本研究的总回报不可混用。
- 缺少年报时查看 `NEED_TWO_DATED_10K_HISTORIES`。只有获得身份使用许可后才将真实姓名及联系邮箱填入本地 `ALPHAMOSAIC_SEC_USER_AGENT`，在新会话执行带 `--strategy filing_strength --extended` 的新研究。已有快照不能补入未来取得的披露。`study-scenario` 和界面的「同一快照重算」只读。

## 输入、口径与限制

主清单 [selection_inputs.json](../../scripts/selection_inputs.json) 固定 141 项。附加 18 项见 [selection_additional.json](../../scripts/selection_additional.json)，只在指定的旧研究复现中使用。目录下的 `additional` 与 `supplement` 分开保存。正式发行包与 Git 均不含原始行情。本机备份只供本机研究使用。软件许可不授予数据再分发权。

| 内容 | 来源与取得方式 | 解释 |
|---|---|---|
| 成分、行情和 SPY | [Johnbrick123 历史档案](https://github.com/Johnbrick123/sp500-data) | 每个观察保留来源编码，含拼接与修复记录。原始开盘、拆股口径、分红到账和退市清偿证据不足。不得赋予真实开盘执行资格 |
| 按日期的 CIK 与行业 | [riazarbi](https://github.com/riazarbi/sp500-scraper) 的指定提交 | 使用决策日前可得的最近快照，检查近 126 个交易日代码复用。历史标签不能完全替代永久证券标识 |
| 原始年报 | [SEC 财务报表数据](https://www.sec.gov/data-research/sec-markets-data/financial-statement-data-sets) 的 [指定镜像](https://huggingface.co/datasets/syncster-data/economic-data) | 原始 10-K、同一份年报内本期与比较期、美元和正总资产。披露次日规则、最长申报年龄 460 日、报告期年龄 550 日。档案取得时间晚于研究年份 |
| `supplement/sptr.json` | [Yahoo Finance 的 ^SP500TR](https://finance.yahoo.com/quote/%5ESP500TR/) | 核对美元、指数名、证券类型、纽约时间与全部交易日。2014-12-31 开始共 2,767 个估值，后续 2,766 个日收益。使用第三方提供的指数序列，无直接数据许可认证。与 [S&P DJI 原表第 2 页](https://www.spglobal.com/spdji/en/documents/performance-reports/dashboard-sp-500-factor-2025-12.pdf#page=2) 逐年核对，2015–2025 全部 11 年在百分比保留两位小数时一致，最大绝对差 0.4631 bp。没有逐日官方认证 |
| `supplement/ff5.zip` 与 `mom.zip` | [Kenneth French 数据库](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html) 中的 [FF5 日频](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Research_Data_5_Factors_2x3_daily_CSV.zip) 和 [动量日频](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Momentum_Factor_daily_CSV.zip) | 仅作事后 CAPM 与六因子解释。日收益减无风险收益，截距和载荷用 21 阶 Bartlett 权重 HAC 标准误与双侧 95% 区间。修订值不进入信号 |

补充输入于 2026-12-27 UTC 取得。指数查询为 `/v8/finance/chart/%5ESP500TR`，`period1=1417392000`、`period2=1767312000`、`interval=1d`。三项响应的原始字节摘要固定在[实验协议](../../src/alphamosaic/enhanced/protocol.json)。重新下载可能改变元数据或历史值。先恢复相同版本，修订数据另建版本和协议。文件摘要仅验证一致性。SPTR 不能用价格指数替代，基准缺失时本版本阻断完整研究。

## 可复核的四类实验

固定协议 AM-20261227-A1 先于新结果登记。本地记录不具有外部时间戳认证。2015–2026 年整段已见，档案实际计分止于 2025 年末。29 个挑战者分属四类，另有 13 个对照。候选与成本、相位和删除压力路径分别记录。按预设顺序先考虑未定价退出、回撤与波动上限及 30 bp 方向，再按 252 日滚动超额胜率、63 日胜率、换手和稳定名称排序。若所有候选都有未定价退出，探索代表仍不具确认资格。完整负结果可复核。

| 家族 | 实现与失效条件 |
|---|---|
| 指数增强，8 项 | 固定 `core_quality` 每 21 个交易日决策，126 日连续可交易成员，按最近 60 日成交额中位数择一类股，缺失按稳定标签。以盈利能力、年度利润变化除以本期资产、跳过最近 21 日的 104 日动量、63 日负波动率的百分位中秩等权。固定 60% SPY 和 30 个主动发行人各 40%/30，保留前 45 旧持仓。数量不足保留现金。主动比重、纯主动、缓冲、低波和财报信号逐项对照。核心仓稀释选股、主动换手吞噬超额时失效 |
| 质量与趋势，10 项 | 财报稳定性、行业内排序、残差趋势、截尾、盈利下限及移除规模代理。除岭回归外使用 70% 主动仓。`large_profit` 为两年净利润均正的发行人，盈利能力和动量各一份、两年净利润较小值两份。后者暴露公司规模，不能把它解释成纯盈利质量。岭回归按整日切分，2019–2025 逐年外层，年初之前留一年验证，标签结束另隔离 5 日，每日等权。验证 IC 非正使用登记的固定规则，早期持仓连续继承。时间折少、景气反转和行业结构变化均可失效 |
| 成本与风险，6 项 | 同一四因子排序下比较逆波动、63 日样本协方差、50% 对角收缩、跟踪方差加换手惩罚、无缓冲与改善阈值。凸投影约束主动目标单票占总资金最多 5%。短窗估计不稳定，持有缓冲会延迟退出 |
| 错峰与宽度，5 项 | 统一现金账本，三组目标间隔 7 个交易日轮换，首次用相同目标。宽度规则只看当时正动量比例，弱于一半时主动份额降至 20%。避免事后牛熊标签。信号同质时错峰只增加交易 |

原始简单对照保留旧持仓数及集中度以便解释。10 股集中基线可能超过新规则 5% 限额。目标上限与日后漂移分开记录。SPY 底层穿透并无完整历史权重。行业和规模均依赖当时可识别的发行人。对 `no_filing` 的消融在同一合格池内移除财报因子，额外的价格单因子与全池等权才放宽年报覆盖限制。

### 交易和压力

信号只用前一收盘已见数据。下一收盘用复权总回报单位重建，先卖后买，收盘价格仅用于当时计价和费用后目标预算。初始 100,000 美元，以 2014-12-31 成本计入首个收益。零现金利息，无融资，无终端强平。总回报已含分红，禁止再加现金股利。无报价时按最后计价回收与归零分别复算，两者是压力情景，真实清偿可能超出两端。10,000 美元整数对照按供应商收盘价将目标金额下取整，复权单位仍为记账单位，缺完整公司行动时不认证为真实股数交易。

买卖各收 10 bp 费用与 5 bp 滑点。0、20、30、50 bp 逐笔复算，每次在模型内重投。冲击项另加 100 bp 乘以成交额与此前 60 日成交额中位数比值的平方根，普通订单限制 0.1% 参与率，强制退出仍按假设回收。另有 2% 现金利息、0/7/14 日相位、逐一删除和同时删除前三名股票。剔除按指定成本下主动股票净美元贡献排序，移除后重新排名和持仓，属于事后反证。删除最强超额年度是成对删日诊断。盈亏平衡区间用重算二分，最窄 1 bp，无法保证全域单调。

### 如何复核

- `index.html` 提供主要差距和链接。`registry.json` 固定代码、输入、参数、案例和时间折。`data_coverage.json`、`coverage.csv`、`decision_inputs.parquet` 分别记录来源、逐日筛选和逐项年报及特征。
- `forced_exits` 与 `member_removals` 均是成分移除计数。全体被动退出 `involuntary_exits` 合并移除与未定价事件并去重。每条规则有 `daily.csv` 和压缩的 `positions`、`orders`、`trades`、`targets`、`misses`、`pnl`，可复核单位、现金和费用。`paths.parquet` 保存逐日情景，`cases.json` 保存未定价、成本、行业之外的个股贡献和失败情景。`returns.csv.gz` 对齐总回报。
- `annual.csv`、`windows.csv`、`rolling.csv`、`summary.csv`、`scenarios.csv` 和 `factor_regression.json` 分别记录年度、完整 63 日、滚动 252 日、汇总、压力和因子解释。默认复合年化按每年 252 个交易日，另列 11 个完整日历年的终值年化。完整窗以外的尾段仍留在连续账本。
- 完整运行另有 `signals.csv`、`predictability.csv`、`outer.json` 和 `outer_daily.csv.gz`。每个日期截面只算一个观测，5、21、63 日标签的缺失单列，重叠标签不计为独立检验。外层路径为已见开发数据。
- `inference.json` 保存同步自助法和区间，`gates.json` 分开给出数据资格与效果，`scorecard.json` 为固定主候选保留同构的空白独立成绩单。参见[推断与复算](inference.md)、[旧版归因](legacy-attribution.md)、[外部系统边界](project-comparison.md)。

## 前向操作

1. 封存协议、引擎、锁文件和固定主候选 `core_quality`。本轮仅封存研究设计。探索代表、历史最高值与原始简单基线无权替换封存主候选。
2. 只有另获授权才启动单独的前向采集。按纽约交易日保存生效成分、永久证券 ID、初始财报披露和获取时间、原始开盘与可交易性、分红权益和支付、退市和清算、SPTR 与 SPY 同步观测。每次新增数据写入不可回填的快照，异常保留原记录和独立修正。历史档案重建器不会自动拉取未来数据。
3. 前向状态分为 `NOT_STARTED`、`WAITING_FOR_MATURITY`、`MATURED_UNVERIFIED`、`VERIFIED`。日常工具只读查询 `get_forward_performance`，已有纸面篮子可用 `study-forward` 校验。单次 63 日观察不能证明长期超额。
4. 原 A1 截止 2031 年末的日历预计仅 1,255 个交易日，无法凑足 20 个完整窗口。[A1-F1 日历附录](../../src/alphamosaic/enhanced/holdout.json) 在未来样本开始前独立登记 2027-01-01 至 2032-12-31 六个完整年度，不在 2031 年中途查看。经济、验证和样本门槛不变。最早在 2033 年由独立审核人确认时间顺序、可交易开盘账本、永久身份、未使用样本、至少 20 个不重叠窗口及一次性审阅条件。未齐全时保持封存。先将唯一解封编号和输入摘要写入独立只追加登记簿，再调用统计核验器。无合格样本时保持空值。解封后的样本不可当作新验证集。当前没有托管的未来数据或受信时间戳设施。
5. 未取得单独授权不执行 `--freeze`，不安排后台任务，不接入账户。从软件通过到策略确认没有自动转换路径。

### 可执行的元数据检查

使用 `& $am cli archive-forward` 、`alphamosaic-evidence` 的 `forward_calendar` 或对已有历史研究调用 `research_evidence(section="forward")`。这些只读入口显示当前信号码摘要、日历、所需字段、已收回执数与成熟状态，始终禁止自动解封。单凭本机摘要不能验证第三方托管、数据真实性和当时可得性。

若未来另获采集授权，在独立保管人处封存资产、成交和收益。研究根的 `archive-observations/AM-20261227-A1-F1/` 只允许依次放入每个已结束 XNYS 交易日的 `YYYY-MM-DD.json` 元数据回执，大小至多 4 KiB。每项为字符串，严格匹配命令返回的字段。程序不会创建此目录。回执格式也可在 [隔离时钟测试](../../tests/test_enhanced_forward.py) 查看。

- `date` 为交易日，`candidate`、`holdout`、`protocol`、`signal_code_sha256` 来自检查命令。`previous_sha256` 首日使用日历修订摘要，之后使用前一日回执的原始字节 SHA-256。
- `known_at` 不晚于 `decision_at`。决策在前一收盘后、当日开盘前，`open_at` 对齐交易所开盘，`recorded_at` 在当日收盘后且不晚于当前。四项均为有时区偏移的 ISO 8601 时间。
- `inputs_sha256`、`targets_sha256`、`settlements_sha256`、`corporate_actions_sha256`、`sptr_sha256`、`spy_sha256` 指向独立托管的当日证据。拒绝额外收益字段、缺日、断链、未来回执和链接替换。不得把模拟时钟用作实际进度。

## 研究依据与取舍

- [Harvey、Liu 与 Zhu](https://www.nber.org/papers/w20592) 说明因子筛选中的多重检验问题。同步比较全家族，并保留早期搜索次数无法完全追溯的限制。
- [Novy-Marx 的毛利润研究](https://www.nber.org/papers/w15940) 提供盈利能力假设。本档案使用可得净利润和资产，未声称复现毛利润因子。[动量综述](https://www.aqr.com/-/media/AQR/Documents/Journal-Articles/JPM-Fact-Fiction-and-Momentum-Investing.pdf?sc_lang=en) 支持把趋势作为可否证假设。
- [Novy-Marx 与 Velikov](https://www.nber.org/papers/w20721) 研究异常收益与交易成本，促使本研究同时保留进入和持有阈值、无摩擦对照及成本压力。
- 参考 [LEAN](https://github.com/QuantConnect/Lean) 分离信号与执行，[PyPortfolioOpt](https://pyportfolioopt.readthedocs.io/en/latest/RiskModels.html) 的风险模型讨论，以及 [Qlib](https://github.com/microsoft/qlib) 的时间切分工作流。实现保留在 AlphaMosaic 内部，全程不依赖外部经纪或模型。外部文献和框架均不能证明本地结果有效。
