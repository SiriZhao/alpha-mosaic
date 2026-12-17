# AlphaMosaic 0.5.0 · 宿主集成验收 · 2026-12-17

[接入说明](README.zh-CN.md) · [原生 Skill](skills/alphamosaic/SKILL.md) · [实测数据](docs/evidence/20261217-v050-5cea2b9b/acceptance.json) · [尚待验证](NEXT_STEPS.md)

分支 `codex/native-agent-v050` 从 0.4.0 提交 `cb7946fb6d310872e4d3666590f69dcd6df86f77` 创建。原开发工作区和三个宿主的全局配置保持不变。接入包内含 Skill、基础 wheel 和锁定依赖清单。首次使用需要 uv 和下载依赖的网络条件。没有常驻进程、付费模型或券商账户要求。

## 发行范围

本页保留 0.5.0 的原始软件验收。公开发行版在此基础上调整了包元数据、说明文档和源码包内容，未修改研究引擎、原生 Skill 或 MCP 实现。发行文件的实际哈希以 [v0.5.0 的 SHA-256 清单](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.5.0/SHA256SUMS-0.5.0.txt) 为准。另见 [公开页面验收](https://github.com/SiriZhao/alpha-mosaic/actions) 和 [版本发布记录](https://github.com/SiriZhao/alpha-mosaic/releases/tag/v0.5.0)。

## 真实宿主

执行 `python scripts/verify_agent_hosts.py --bundle dist/alphamosaic-agent-0.5.0.pyz --live`，每轮新建项目、宿主配置和缓存。首次本地验收时的候选包 SHA-256 为 `2ec3a6ba3f3a90a247a50aed1e7508e872d27e3d0739023cebb663daba252317`。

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
