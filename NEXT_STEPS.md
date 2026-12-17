# 下一步 · 0.5.0 · 2026-12-17

1. 在各自已授权、使用常用模型的真实客户端会话中，分别验证自然语言自动选用、显式调用、检索来源和长期复盘。使用 [原生 Skill 行为用例](tests/test_native_skill.py) 中的正反例，记录宿主版本与模型。当前协议测试没有发送模型提示，独立 Codex 子任务采用显式加载。
2. 以 OpenCode 2 实际 CLI 复测新版配置。目前安装器已有两种格式的合并和移除测试，真实验收版本为 1.19.6。发布之前另验 macOS 和远端 CI。
3. 需要基本面时依照 [SEC 访问说明](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data) 配置真实联系信息，检查披露日、单位和缺失字段。付费模型、Danelfin、OpenBB/Nasdaq 和 ChatGPT 远程工作区按权限分别验收。它们均不阻塞原生 Skill 的基础研究。
4. 新增前向样本需等到真实交易日到期。对历史成分、退市、分红和复权做独立验证。情景工具展示逐窗收益和跨窗成本合计，定位具体成交差异仍需逐笔重放。
5. 本地交付尚未发布。远程发布时核对仓库身份与授权，并针对拟发布提交执行 CI。

[中文接入说明](README.zh-CN.md) · [当前验收](CURRENT_STATE.md)
