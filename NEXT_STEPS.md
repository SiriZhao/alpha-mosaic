# 后续验证 · AlphaMosaic 0.8.0

截至 2026-12-29，安装、浏览器、项目接入和六技能离线评测已有[验证记录](CURRENT_STATE.md)。新条件使用关联的新目录，原条件续跑前先核对已封存的尝试。保留首次超时、降级、被拦截和答错的记录。

1. **修复可选依赖。** [公告](SECURITY.md)列出的兼容修复版发布后，重新锁定 Pillow，复查基础、终端和全扩展环境，重新构建并复测 Windows、浏览器及宿主。保留当前审计结果。
2. **真实六技能盲测待执行。** [评测入口](scripts/codex_eval/README.md)已准备 30 道正式题和 90 个槽位，真实测量为 0/90。先用 `python -m scripts.check_eval_hosts --out <新的私有绝对路径> --check-quota --include-opencode` 复查。当前两端均受阻。隔离环境须能确认 ChatGPT 订阅内含额度和 `gpt-6.3-astra`，维持工具、网络和单会话限制。不得复制认证资料、启用额外积分或改用 API。首个真实预试仅跑一题，核对事件、消耗和清理后补齐六项预试与六个负对照，再做正式测量。回归、新题和不同宿主分别计分。OpenCode 的固定加载记录不能计入自动选技指标。
3. **恢复外部覆盖。** 使用获准的 SEC 联系身份验证 Companyfacts。复测 OpenBB Nasdaq 的历史长度、交易日和复权信息，查明筛选超时，保留失败响应分类。不得把 5 行截断历史放入年度比较。
4. **补齐时点数据。** 补全永久身份、当时成分与披露、退市结算、原始开盘、交易容量和报价。核实 107 个缺口涉及的 52 个证券标签，旧回放保留末价与全损重建。新输入创建独立协议和报告。
5. **保护未来样本。** 2015–2026 已见，停止在该段选择参数。保持 AM-20261227-A1 的 `core_quality` 与 A1-F1 事先约定的 2027–2032 年范围。2031 年预计只有 19 个完整窗口，不提前查看。依照[前向操作](docs/reference/archive-guide.md#前向操作)另行授权独立保管与复核。最早 2033 年检查至少 20 个非重叠窗口以及其他门槛，未齐备时保留空值。

## 复核公开演示

更新案例时同步复核[汇总表](docs/reference/nvda-stress.csv)、两种语言的说明、基准口径和页面显示。通过 `python scripts/build_pages.py --output public` 生成至新目录，再用 `scripts/site_acceptance.py --page` 分别测试 `public/index.html` 和 `public/zh/index.html`，每次指定新的 `--output` 目录。实际访问、下载和使用反馈需要上线后另行观察，不能从测试通过数推断。

[当前实测](CURRENT_STATE.md) · [安装与工具](docs/agent-suite.md) · [统计方法](docs/reference/inference.md) · [数据服务](docs/reference/adapters-070.md)
