---
name: alphamosaic-forward
description: 查询前向观察、冻结选股篮子的 63 个交易日进度、纸面信号或历史策略 F1 封存日历。Use for prospective observation status and explicitly requested paper evaluation. 不用于普通历史回测、价格预测或交易执行。
---

# 读取未来观察状态

先识别观察类型，沿用用户语言。默认只读，严禁把历史重放、纸面信号或封存元数据解释成真实成交或已验证的超额收益。

## 历史成分策略的独立观察

用 `alphamosaic-evidence` 的 `forward_calendar` 读取固定日历、候选、已收到的观察数、完整窗口、缺口、最早复核日和独立性状态。不得以当前日期自动认定已通过。未开始、等待到期、已到期未核实和已核实分别对应 `NOT_STARTED`、`WAITING_FOR_MATURITY`、`MATURED_UNVERIFIED` 和 `VERIFIED`。若 `BLOCKED`，保留诊断。这个工具只读取元数据，不接受外部验证时间，也不能提前打开结果。当前接口本身无法授予 `VERIFIED`，仍需独立托管与复核。按返回的 `alpha` 与 `independent` 报告，不以单窗替代完整验证。

## 普通市场篮子

通过 `alphamosaic` 的 `research_recall` 找到原研究，或沿用指定编号。查 `research_evidence` 的 `selection` 和 `forward`。仅有原始冻结记录才可能进入后续观察。已存在后续同池快照时传 `followup_run_id`，不可倒填或改写冻结日。保留 `NOT_FROZEN`、`PENDING_HORIZON`、`BLOCKED`、缺失收益与诊断。`OBSERVED_DIAGNOSTIC` 只是一段观察。

## 个别纸面信号

调用 `get_signal_history` 和 `get_forward_performance`（可按 `symbol` 过滤），分列已到期和仍待观察的记录。仅当用户明确要求更新具体信号时，才用已有 `signal_id` 调一次 `evaluate_forward`。这会请求行情并追加本地观察。明确要求新建纸面跟踪时才可用 `research_start` 的 `freeze=true`，用 `research_status` 按编号退避轮询，15 分钟后留号续查。检查实际返回的冻结证据，不追溯冻结旧研究。

回答引用真实编号或日历协议、截止日和证据位置。不访问账户，不创建定时任务，不为缺失观测生成替代值。
