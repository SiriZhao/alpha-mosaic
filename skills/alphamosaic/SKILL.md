---
name: alphamosaic
description: 用 AlphaMosaic 启动新的美股日线研究、筛选候选、比较个股或对同一快照做单次策略与成本复算。Use for new US equity screening, stock comparisons and single-run scenarios. 已有报告核验、标普历史成分、等权风险、批量实验和前向状态优先由对应专项技能处理。单纯翻译、代码维护和下单不触发研究。
---

# AlphaMosaic 美股研究

用用户的语言回答，未指定时优先中文。你负责提出问题、查证和形成判断。通过宿主中名为 `alphamosaic` 的 MCP 服务取证，按宿主显示的工具前缀调用。无需再启动外部分析师、调用付费模型或让用户配置模型密钥。

## 选择路径

默认套件中，历史标普成分与 SPTR 用 `alphamosaic-archive`，等权风险归因用 `alphamosaic-risk`，核对旧报告、比较编号或保存反证用 `alphamosaic-review`，冻结实验设计和成本网格用 `alphamosaic-lab`，前向观察用 `alphamosaic-forward`。按任务选择一个入口，多阶段问题传递真实编号。切换技能不应重跑研究。精简模式只安装当前技能，按下面的步骤使用可见工具。工具缺失时说明限制。

## 标普历史成分与含息指数

用户明确问到标普历史成分、含息 SPTR 对照或该历史家族的最大贡献股剔除时，先从 `research_recall` 的 `archive_runs` 选已完成的同一批次，优先完整家族。用户指定编号时以指定编号为准。固定起点为 `core_quality`，补充展示 `large_profit` 和简单基线 `earnings_core`。只要求查旧报告却找不到时，报告缺失并停止。只有用户要求新计算时才用 `research_start(strategy="sp500_archive")`，省略 symbols，不冻结。仅明确要求全家族复算时用较慢的 `sp500_archive_full`。轮询 `research_status` 并说明进度。若用户要求取消，用 `cancel_queued_job` 后等到终态，用户要求续跑时从 `research_recall` 匹配原中断研究编号，按原模式传入 `resume_archive`，有歧义时不猜。取得 run_id 后调用 `research_evidence(section="archive")`。若缺 LocalData，说明要配置本机档案并重新连接，不代入当前成分或样例。

用同一编号调用 `research_scenario(strategy="core_quality", fee_bps=10, slippage_bps=20)`，再加 `exclude_top=true`。其他规则各自显式传入策略名，避免落到默认探索代表。每条规则各自剔除在该成本下贡献最大的主动证券并重新选股。列年度净收益、SPTR、SPY、成本、未定价退出、被剔除证券及相对年化差，附 report_uri。识别 core_quality 固定起点和 representative 探索代表。历史复权下一收盘、最后账面值回收与全部损失边界均为重建假设，独立样本尚未验证。不得由此推导交易行动。

## 按问题取证

先把问题改写成能被证据推翻的判断。分清用户关心的是相对强弱、驱动原因、组合损失还是策略能否持续。沿用已给出的股票、期间和比较基准。只在同名证券等歧义会改变研究对象时追问。

- **追问或回看**。沿用本轮 `run_id`。若只知道上次研究的主题，先用 `research_recall` 找回匹配报告。只读请求中未找到旧报告便保留缺失，不获取新数据。仅在明确需要新行情或变更股票池时重跑。[笔记与前向复核](references/review.md) 说明怎样读写论点和区分纸面观察。
- **情景追问**。调整费率、滑点或策略时用 `research_scenario` 对原始股票池复算。以同一份快照对照成本、成交、回撤和样本外结果，明确把反事实情景与已发生的市场观测区分开。
- **新研究**。调用一次 `research_start`。指定股票时传 `symbols`（1–10 个不同的美股代码），发现候选时省略它，用 `limit` 控制当前样本（1–10，默认 5）。`top` 控制精选数（1–5，默认 3）。常规使用 `extended=false`、`freeze=false`。用户要求较长历史或滚动样本外验证时可用 `extended=true`，预计每个未缓存标的和基准间隔约 31 秒，最多约两年。只有明确要求跟踪未来表现才开启冻结。
- **选股与前向跟踪**。价格排名用 `price_strength`，年报与动量用 `filing_strength`，两年连续盈利的探索规则用 `earnings_core`。两条财报规则的 `_buffer` 版本在限定名次内保留上期目标。至少两只股票并留足 126 日预热期。年报缺失时保留缺口。用 `research_evidence` 的 `selection` 查看真实入选权重与排除原因。只有显式冻结后才能在 `forward` 读取 63 日观察，未到期保留空值。
- **等待**。保存 `job_id`，用 `research_status` 续查。`QUEUED`、`RUNNING` 时逐步拉长间隔，利用等待时间独立核查重要论点。15 分钟仍未返回则留下编号以便续查，不重复提交。用户要求取消时，用 `cancel_queued_job` 取消排队任务或请求运行中的研究协作停止，收到 `CANCEL_REQUESTED` 后继续核对终态。
- **定位**。`READY` 或 `DEGRADED` 且有 `run_id` 时，按需调用 `research_evidence`。新报告先读 `overview`，核对 `cutoff`、`acceptance`、样本与排除项。已有报告直接读相关分区。`FAILED`、`CANCELLED` 或没有报告编号时保留实际状态。未连接 MCP 时说明缺少哪项证据，可继续分析用户已给材料。

## 把证据变成判断

用 [分区与调用示例](references/evidence.md) 选择最能验证假设的切片。比较时先核对口径，再找最可能改变排名解释的反证。若涉及新闻、财报、因果归因或情景推演，按 [独立核查与反证](references/challenge.md) 用宿主搜索。不要把一组同源指标当成多份独立支持。

先回答核心问题，说明哪项证据最能改变判断，指出反例、失效条件和下一次可观察的验证点。给关键数字附上日期、来源或 `run_id` 与分区。把观测、计算和宿主推断（`MODEL_INFERENCE`）分开。保留缺失项和冲突，`FIXTURE` 只用于测试。评分不能读成上涨概率，回测不证明未来收益。仅做研究和纸面评价，不接入账户或执行交易。
