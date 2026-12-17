# 下一步 · 0.4.0 · 2026-12-17

1. 用 `alphamosaic forward-status` 查看已冻结的研究信号，完整交易日到期后用 `forward-evaluate` 更新 T+5、T+20、T+60。首次验收没有成熟样本。不得把历史滚动窗口当作前向业绩。
2. 需要基本面时，按 [SEC 访问说明](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data) 配置真实的 `ALPHAMOSAIC_SEC_USER_AGENT`，复核财报披露日、单位和缺失项。OpenBB/Nasdaq、Danelfin 和外部模型按各自许可与凭据单独实测，保留无权限和失败结果。
3. 在具备权限的 ChatGPT 工作区验证端点认证、工具发现、研究任务和报告回读。当前 stdio 和认证 HTTP 只在本地验证。接入前检查数据许可和会话隔离。
4. 对需要严格时点结论的研究补齐历史成分、退市与公司行为，再用独立留出数据验证。当前股价重放没有这些资格。
5. 若要发布，先核对远端身份、分支和授权，再对拟发布提交执行远程 CI（包括 macOS）。本次为本地交付，未创建远程分支、标签或 Release。

复跑入口见 [中文说明](README.zh-CN.md)。每次在线验收使用新的本地输出目录，避免把昨日缓存当作冷启动结果。
