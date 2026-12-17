# AlphaMosaic 0.6.0 · 选股和前向观察 · 2026-12-18

[研究方法与实测](docs/reference/selection-study.md) · [交互页面](https://sirizhao.github.io/alpha-mosaic/#selection) · [本地验收摘要](docs/evidence/20261218-v060-selection/acceptance.json) · [发行说明](docs/releases/v0.6.0.md) · [待验证事项](NEXT_STEPS.md)

## 收益与风险

- `HISTORICAL_RECONSTRUCTED`，`NO_DEMONSTRATED_ALPHA`。基于原 AAPL、MSFT、JPM 价格快照与已申报的 10-K，`filing_strength` 在五个 63 日窗口扣费复合收益 42.32%，对照 SPY 28.04%，赢 4 窗。最大回撤 23.39%。去掉末窗后策略落后 7.28 个百分点。
- 2015–2025 年标普历史成分池主候选年化 9.50%，SPY 13.46%，赢 17/43 窗。96 项主比较均未通过预设筛选。120 项追加分析和 60 项换手试验均为探索。换手缓冲在 60 组中全部降低换手，42 组净收益改善，20 组增加胜场。未改变默认策略。
- 四份公开 CSV 共 292 行，分别从保存的研究和 SHA-256 固定的归档复算，文件逐字节一致。另一套计算按证券数量和现金重建，核对 528 行主候选排名、12 条路径与同期 SPY。两种方法使用相同的整理后数据，不提供独立数据认证。
- `NOT_VERIFIED` 包括严格时点数据、退市清算、真实成交与独立前向表现。此次未冻结用户信号，未连接账户。未配置 SEC 联系身份，Companyfacts 在线链路未实测。真实申报来自已校验的 SEC 历史归档，单独检查五种新规则，原始仅含行情的报告无法离线增加年报。

## 本地软件验收

- Python 3.12.14，uv 锁文件、Ruff 和 Pyright 通过。完整离线测试 **645 passed, 2 skipped**。单独显式启用的 Yahoo 与 Market History 网络测试 **2 passed**。两轮各有 4 条日历依赖弃用警告。100 日三资产固定样本重复回放一致，仅为软件验证。锁定依赖的 pip-audit 当次未报告已知漏洞。
- 0.6.0 基础 wheel 在空目录独立安装，依赖一致性、doctor、固定样本股息与对账、周线实验通过。接入包嵌入的 wheel 与单独构建的 wheel 字节一致。干净环境通过 stdio 检查精简版 10 个和完整版 39 个工具，五条新规则的选股证据与存档一致，CLI 与 MCP 的情景差额和未冻结状态一致。30 个报告文件校验值不变。
- Codex 0.178.0、Claude Code 2.1.351、OpenCode 1.19.6 分别在隔离项目通过 Skill 发现和 MCP 连接。Codex 通过原生协议完成 100 日公开行情研究，并核对滑点情景。宿主付费模型调用 `NOT_RUN`，自然语言自动选用和远程 ChatGPT 接入 `NOT_VERIFIED`。
- 在全新隔离目录核对原版 0.5.0 接入包的公开摘要，安装后原地升级 0.6.0，再次运行接入命令没有额外变动。新接入包的 10 项工具握手通过，断开后 3 份旧客户端配置及原研究副本的 6 个文件字节不变。
- 首次[分支 CI](https://github.com/SiriZhao/alpha-mosaic/actions/runs/50105425359) 的三个基础平台通过，质量检查在收集用例时找不到离线研究模块。在 Windows 用相同控制台入口复现。仅为 pytest 声明仓库根导入路径，解决控制台入口与模块入口的差异。该改动不改变已发布研究数据或应用运行路径。
- 中英文离线页在 Chrome 159、320/390/768/1360 像素视口下核验 2,336 个组合。未发现横向溢出和主动远端请求。页面随包分发。远程构建与部署记录见 [GitHub Actions](https://github.com/SiriZhao/alpha-mosaic/actions)，最终文件摘要见 [SHA-256 清单](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.6.0/SHA256SUMS-0.6.0.txt)。

---

# 量化研究候选 · 2026-12-17（历史记录）

基于本地 `origin/main` 的 `c9d09401cba9453a5cccca06515bb2aae2a0b560`，分支 `codex/quant-research-20261217`。保留 0.5.0 包版本，下面是本地候选的验证记录，不替换已发布版本。详见[研究报告](docs/reference/quant-study.md)、[完整汇总](docs/reference/quant-summary.csv)及[待验证事项](NEXT_STEPS.md)。

**收益目标未通过。** `diversified_tilt` 作为可选策略接入原引擎。默认仍为 `multi_factor`。原三股 5 个重置窗口中，两者分别为 27.12% 和 6.85%，SPY 为 28.04%，同池等权买入持有为 28.91%。新方案赢 3 窗。2015–2025 年，行业基金和风格基金两组长样本中的候选年化为 11.07%、12.50%，均低于 SPY 的 13.46%。缺少完整历史时点认证和独立前向证据，保留 `NO_DEMONSTRATED_ALPHA`，未冻结新观察，未连接券商。

- 32 个输入文件按 SHA-256 固定，19 组数据、30 个分期、411 行对照与探索。重复运行逐项一致。另一套按持仓金额和二分法求成本的本地核算复验 6 组 ETF 候选结果，另核对 60 组等权买入持有和 240 组逐窗统计。均为历史重建，原始行情不入库。
- Python 3.12.14、uv 锁检查、全部可选依赖、Ruff、Pyright、技能、插件、文档与本地 MCP 验证通过。全套 pytest **602 通过，2 跳过**，跳过项为需显式启用的 Yahoo 和 Market History 联网测试。独立工作树下的 `runtime/quant-17/regression2` 保留测试结果。
- 干净基础 wheel 安装及依赖检查通过。运行 `verify_wheel.py` 的离线合成验收为 `FIXTURE`。独立进程的完整 MCP 有 39 个工具，精简 MCP 有 10 个，协议 2025-11-25。精简 MCP 和 CLI 对已校验的原始研究副本返回相同的真实历史情景。接入包在临时 Codex 目录完成握手。模型自动调用、GitHub CI 和远程发布未运行。
- 本地候选 wheel SHA-256 为 `353272b96192adb9047c66290ed992acd59781b23affe8593291a2d416caaae5`，接入包为 `8a2bfead9c8125621c593c344620ed4ef19eb401089a4a026ded68317a850238`。接入包内 wheel 与单独构建的 wheel 完全相同。
- 本地历史研究 `runtime/quant-studies/dc2a2b60e04948d8a36648fa82c7e089/index.html` 支持两个成本档、三个样本与四个策略，已用无头 Chrome 验证两种尺寸下共 48 个组合。三股复算见 `runtime/quant-studies/612f91e937e043cc93167cd6c14330f2/snapshot.json`。两者只保存在研究工作树。

---

# AlphaMosaic 0.5.0 · 宿主集成验收 · 2026-12-17

[接入说明](README.zh-CN.md) · [原生 Skill](skills/alphamosaic/SKILL.md) · [实测数据](docs/evidence/20261217-v050-5cea2b9b/acceptance.json) · [尚待验证](NEXT_STEPS.md)

分支 `codex/native-agent-v050` 从 0.4.0 提交 `cb7946fb6d310872e4d3666590f69dcd6df86f77` 创建。原开发工作区和三个宿主的全局配置保持不变。接入包内含 Skill、基础 wheel 和锁定依赖清单。首次使用需要 uv 和下载依赖的网络条件。没有常驻进程、付费模型或券商账户要求。

## 发行范围

本页保留 0.5.0 的原始软件验收。公开发行版在此基础上调整了包元数据、说明文档和源码包内容，未修改研究引擎、原生 Skill 或 MCP 实现。发行文件的实际哈希以 [v0.5.0 发行页的 SHA-256 清单](https://github.com/SiriZhao/alpha-mosaic/releases/tag/v0.5.0) 为准。另见 [公开页面验收](https://github.com/SiriZhao/alpha-mosaic/actions) 和 [版本发布记录](https://github.com/SiriZhao/alpha-mosaic/releases/tag/v0.5.0)。

## 真实宿主

当时使用 [0.5.0 的接入包与验证命令](https://github.com/SiriZhao/alpha-mosaic/blob/v0.5.0/CURRENT_STATE.md) 执行 `--live` 检查，每轮新建项目、宿主配置和缓存。首次本地验收时的候选包 SHA-256 为 `2ec3a6ba3f3a90a247a50aed1e7508e872d27e3d0739023cebb663daba252317`。

| Windows 客户端 | 实际检查 | 边界 |
|---|---|---|
| Codex 0.178.0 | `skills/list` 确认启用，10 个 MCP 工具。原生 `mcpServer/tool/call` 完成新研究、轮询、7 份证据查询、逐指针校验、召回和滑点复算 | 通过 app-server 协议执行，模型回合 `NOT_RUN` |
| Claude Code 2.1.348 | SDK 初始化发现技能，`mcp_status` 已连接并返回 10 工具 | 未向 Claude 模型提交请求 |
| OpenCode 1.19.6 | `debug skill` 找到项目技能，`mcp list` 已连接 | 未向其模型提交请求，v2 只测配置生成与合并 |

独立 Codex 子任务显式读取项目 Skill，通过生成的 stdio 配置对真实报告进行多轮问答。模型找回原报告，区分强弱排名与基准表现，核对 MSFT 的风险贡献以及滑点变化。根据首次复盘补入逐窗基准、同窗对照、费用与诊断，再次复核可正确还原两个情景的五窗复合收益。该试验不验证客户端的自动路由。没有对用户的现有会话或信任配置做改动。

## 实际研究

- Codex 真实短历史研究 `cfbb9352f08e4af3ada29827df146163`，AAPL、MSFT、JPM、SPY 和 QQQM 各 100 日。组合评价、候选研究及策略回放均有输出。历史不足，滚动分析为 `BLOCKED / INSUFFICIENT_OOS_SAMPLE`。
- 同一接入包在 WSL Ubuntu 24.04 的全新项目通过隔离 stdio 客户端完成真实短历史任务 `e6a52b2673644c4791f6c2be621f8b71`。关闭、重连、回执与情景复算通过。
- 本机研究目录通过 `scripts/agent_smoke.py --live --extended` 验收。逐窗明细改动前的冷启动编号 `14de248733b546168dd570d98777724c`，五个数据源请求均未命中缓存，含 MCP 初始化 135.84 秒。升级到最终接入包后，`5cea2b9b0d97469dbfe7f808c3990a86` 五次缓存命中，含初始化 6.22 秒。两轮均使用 Market History 截至 2026-12-16 的五组 502 日日线。校验后的完整 study.json 为 50,748 字节，概览紧凑 JSON 为 2,782 字节。两者采用不同格式与字段，不能折算为模型 token 或费用节省。
- 同一研究截止时间、原始股票池与单边手续费 10 bp 下，滑点从 5 调至 10 bp，全期净收益从 6.47% 降至 5.83%，五窗合计 315 日的复合收益从 6.85% 降至 6.42%。两者各有 2 窗跑赢无摩擦价格基准 SPY。每窗独立重置现金，尾部 61 日未计分。原报告全部哈希不变。
- 数据为 `HISTORICAL / REAL_RECONSTRUCTED`。基本面存在缺失，排名覆盖率 78.57%，扫描 `PARTIAL`，回放执行完成，科学评价 `DEGRADED`。历史成分、历史可知时间、公司行动和成交近似仍有限制。没有冻结新信号，无实际交易，`NO_DEMONSTRATED_ALPHA`。

## 工程质量

- Windows Python 3.12.14 开启两个真实行情用例，577 通过。WSL Ubuntu 24.04 Python 3.12.3 从源码包新建环境，575 通过，2 个联网用例按默认策略跳过。各有 4 条 exchange_calendars 与 NumPy 弃用警告。
- 锁文件、Ruff、Pyright、Skill 格式、兼容插件、旧版 39 工具 MCP 握手及调用、空环境 wheel、CLI doctor 和锁定依赖 pip-audit 检查通过。独立 wheel 的实验、股息、周线及恢复检查使用 `FIXTURE`。
- 中文及含空格路径已验证新接入、重复接入与移除。更新项目配置保留既有其他服务。报告、原始行情及运行缓存未打入发行包。上述本机验收未包括 GitHub CI 和 macOS，云端检查按提交单独记录。
