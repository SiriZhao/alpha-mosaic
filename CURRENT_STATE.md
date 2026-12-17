# AlphaMosaic 0.4.0 · 本地验收 · 2026-12-17

开发基线为 `release/v0.3.0` 的 `ff75d264820792d65483ee5333c65b7b1d8377f2`，交付分支为 `codex/real-research-v040`。原工作区保持不变。未发布到远程。

[机器可读验收记录](docs/evidence/20261217-v040-33c3d2ca/acceptance.json) · [安装及复跑](README.zh-CN.md) · [待验证范围](NEXT_STEPS.md)

## 独立安装后的真实研究

Windows Python 3.12.14 的全新基础 wheel 环境通过依赖检查，未安装 OpenBB、QuantStats、Plotly 或 Streamlit。运行 `scripts/live_acceptance.py --live`，从 [Market History 匿名接口](https://getmarkethistory.com/docs/limits) 取得截至 2026-12-16 的 AAPL、MSFT、JPM、SPY、QQQM 各 502 个完整交易日。原始日线口径为 RAW。未提交原始行情、缓存、密钥或本机报告。

| 验收项 | 实测结果 |
|---|---|
| 首次研究 | `33c3d2caf0cd49f0bc76f0814b798c44`，128.64 秒，0 次缓存命中 |
| 第二次研究 | `8536254a50874fbdbcdb90677851b190`，2.62 秒，5 次命中，两轮策略指标一致 |
| 扫描与研究 | 显式池 3 只均完成个股研究。动态池 5 只中 3 只通过筛选。基本面质量、增长和估值因子缺失，覆盖率 78.57%，扫描为 `PARTIAL` |
| 历史重放 | 排名前声明三股组合，单边费用 10 bp、滑点 5 bp，44 笔模拟成交。5 折共 315 个样本外交易日，SPY、QQQM 各覆盖 5 折 |
| 价格口径 | 完整时段扣费后 6.47%，最大回撤 17.71%。同期无摩擦 SPY 14.87%，QQQM 19.88%。策略落后于两只基准 |
| 前向 | 3 条观察信号，暂无到期结果，`PENDING`。没有券商连接和实际成交 |
| MCP | stdio 与本机认证 HTTP 均完成 39 个工具发现及真实调用，协议 2025-11-25。无认证请求返回 401，后续认证成功。HTTP 读回 stdio 作业及校验后的报告 |
| 稳定性 | 输入错误后同会话继续查询，终态任务跨进程可查，HTTP 测试进程已退出。后半程每约 2 秒采样，观察到的单进程最高峰值工作集 166252 KiB，未测长期运行的内存上限 |
| 可选分析 | 在全依赖环境重读同一快照。QuantStats 0.0.86 的累计收益差为 0，使用相同执行引擎。PyPortfolioOpt 1.6.0 最小波动率计算成功，权重和为 1 |
| 浏览器 | 本机 Chrome 无头方式启动终端、提交研究并重新读取 502 日报告。四个标签页可见，历史与样本外数据可读，关闭后端口已释放 |

以上属于 `HISTORICAL / REAL_RECONSTRUCTED`。历史日线可能修订，当前股票池有幸存者偏差，分红、复权、退市和历史成分未完整验证。每折独立重置现金。历史结果不代表前向或实盘收益，`NO_DEMONSTRATED_ALPHA`。

## 工程验收

- Windows Python 3.12.14，uv 0.13.14，锁定全部扩展和开发依赖。显式开启两个公开行情用例，pytest 560 通过，0 失败，4 条 exchange_calendars 与 NumPy 弃用警告。
- WSL Ubuntu 24.04 Python 3.12.3，独立源码副本全依赖验收，pytest 558 通过，2 个联网用例按默认设置跳过，4 条同类警告。另用空环境安装同一 wheel，三股 100 日真实研究通过，短样本滚动评价按预期 `BLOCKED`。
- `uv lock --check`、Ruff、Pyright、插件和五个 Skills 校验、敏感信息扫描均通过。锁定依赖使用 pip-audit 检查，升级 filelock 后未检出已知漏洞。远程 CI 和 macOS 未运行。
- 独立基础 wheel 的 `scripts/verify_wheel.py` 通过合成实验、FIFO 对账、冻结计划、分红、周线和中断恢复。该部分标记为 `FIXTURE`。
- Windows 经 WSL 启动官方 TradingAgents 1.0.3，任务受理、重开、重复请求复用及数据库回读均通过。隔离空配置终态为 `AUTHORIZATION_REQUIRED`。授权模型、Danelfin、真实 SEC 披露及 ChatGPT 工作区验收均未完成。OpenBB/Nasdaq 未作为最终 wheel 的行情来源，未认证其数据权限或长期可用性。
