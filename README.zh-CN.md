# Alpha Mosaic

**Alpha Mosaic 是一个 Agent 原生量化研究枢纽。** 项目通过可复用 Skills、统一 MCP Server 和面向成熟项目的适配器，把金融数据与量化研究能力提供给 ChatGPT 及兼容 Agent 调用。

Alpha Mosaic 负责协调和校验专业工具，不试图重做所有数据平台、组合优化器、回测框架或 AI 研究项目。自研代码主要负责统一契约、来源追踪、权限边界、离线参考计算和兼容适配。CLI 和可选本地终端用于开发及结果检查；产品主要交互面是 Skills + MCP。

[English](README.md) | 简体中文

## 能做什么

- 查询数据源、研究框架及可选能力的安装和配置状态。
- 通过已支持的数据适配器获取市场及基本面证据；适配范围包括 OpenBB，以及在配置后使用的 SEC EDGAR。
- 通过统一 `ApplicationService` 执行有界市场扫描、个股研究、因子诊断、组合研究、模拟回测及前向信号评估。
- 将确定性研究与可选外部研究服务组合，同时区分有来源的市场观察和模型观点。
- 通过本地 stdio MCP 或经过认证的 Streamable HTTP MCP 暴露统一能力。
- 提供五个可移植 Skills，引导 Agent 调用真实工具并说明缺失数据、来源和限制。

研究功能不代表已证明 Alpha，也不意味着历史数据完整。基于当前证券池的扫描存在幸存者偏差；获取的历史数据可能经过修订，不能自动视作 Point-in-Time 数据。数据服务的软件许可证也不等于其金融数据可再分发。

## 架构

```text
ChatGPT / 兼容 Agent
          |
   Alpha Mosaic Skills
          |
    统一 MCP Server
          |
    ApplicationService
   /       |          \
注册表   数据适配器   研究编排
          |          /      |      \
       OpenBB    QuantStats  LEAN  可选研究适配器
          |
统一契约 -> 来源追踪 / 校验 -> 结构化证据
```

CLI 和 MCP 共用同一个 ApplicationService。领域契约不依赖数据源、CLI 或 MCP 内部实现。适配器隔离上游接口，并分别记录适配器是否存在、是否安装、是否配置、是否实际调用、是否完成计算及结果是否通过验证。详见[架构说明](ARCHITECTURE.md)和[有日期的集成调研](docs/INTEGRATION_LANDSCAPE_2026-11-30.md)。

## 安装和启动

需要 Python 3.12 和 `uv`。

```bash
uv sync
uv run alphamosaic doctor
uv run alphamosaic providers
uv run alphamosaic integrations
uv run alphamosaic mcp serve
```

按需安装可选适配器：

```bash
uv sync --extra openbb --extra analytics
```

安装发布 Wheel 时使用 Python 3.12：

```powershell
python -m pip install .\alphamosaic-0.3.0rc1-py3-none-any.whl
alphamosaic doctor
```

需要时可在 Wheel 安装命令中选择可选依赖，例如
`python -m pip install ".\alphamosaic-0.3.0rc1-py3-none-any.whl[analytics,portfolio]"`。
`openbb` 扩展依赖较多，仅在需要 OpenBB 数据适配器时安装。

OpenBB V5 Nasdaq 适配器在隔离 Worker 中运行。网络故障会明确返回错误，不会替换为 Fixture。部分数据能力可能需要数据服务商凭证，并受其覆盖范围、配额及条款约束。基础安装不要求付费 API。

## Skills

| Skill | 用途 | 主要 MCP 工具 |
|---|---|---|
| `market-scan` | 有界市场扫描及带来源标记的机会发现 | `provider_health`、`scan_market`、`rank_opportunities` |
| `stock-analysis` | 个股研究或有限数量的横向比较 | `analyze_stock`、`compare_stocks` |
| `portfolio-research` | 最多五个标的的多来源研究 | `framework_matrix`、`research_portfolio`、`job_status` |
| `strategy-evaluation` | 透明的模拟回测及前向证据检查 | `framework_matrix`、`run_backtest`、`evaluate_strategy`、`get_signal_history`、`get_forward_performance` |
| `multi-agent-research` | 有界外部框架研究，跟踪任务状态、来源、用量和观点分歧 | `agent_capabilities`、`submit_agent_research`、`agent_task_status`、`agent_task_result`、`cancel_agent_task` |

五个 Skill 文件和插件清单位于 [`plugins/alphamosaic`](plugins/alphamosaic)。请通过 MCP 客户端支持的插件或 Skill 加载方式安装该目录。Wheel 也会将其打包到 `alphamosaic/agent_package`。运行 `python scripts/validate_skills.py` 和 `python scripts/validate_plugin.py` 可检查本地文件结构及工具引用，但不能证明 Skill 已安装到某个账户，也不能证明远程 ChatGPT 已连接。数据不可用时必须保留 `NOT_CONFIGURED`、`UNAVAILABLE`、`INSUFFICIENT_EVIDENCE` 等状态，禁止补造结论。

## MCP 工具

Server 提供系统和数据源状态、框架能力、市场扫描、机会排名、个股分析、标的比较、异步组合研究、外部 Agent 任务提交及生命周期管理、策略评价、模拟回测、前向信号历史及研究报告等工具。通过 MCP 客户端读取当前工具 Schema；本地工具列表不代表已经连接 ChatGPT。

启动本地 stdio MCP：

```bash
uv run alphamosaic mcp serve
```

启动本地认证 Streamable HTTP：设置至少 16 个字符的 `ALPHAMOSAIC_MCP_TOKEN`，然后运行：

```bash
uv run python -m alphamosaic.mcp.remote
```

对外网络部署需要由运营者配置 TLS。密钥必须保存在仓库之外。MCP 不提供券商账户、下单、任意 Shell、任意文件访问或凭证读取能力。

### 连接 ChatGPT

ChatGPT 自定义 MCP App 需要符合条件的套餐/工作区、可访问的 HTTPS MCP Endpoint 或受支持的 Secure MCP Tunnel、认证和工作区权限。本机 stdio 供同一机器上的 MCP 客户端使用，不是远程 ChatGPT Endpoint。Alpha Mosaic 尚未连接真实 ChatGPT 工作区，因此端到端状态是 **NOT_VERIFIED**。请参阅[连接说明](docs/CHATGPT_CONNECTION.md)和 OpenAI 的[当前自定义 MCP 指南](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt)。

## 研究示例

市场扫描：

```bash
uv run alphamosaic scan --universe-limit 10 --top 5
```

个股研究与模拟评价：

```bash
uv run alphamosaic analyze AAPL --fundamentals
uv run alphamosaic research AAPL,MSFT --profile FAST
uv run alphamosaic backtest AAPL --strategy momentum
```

结果取决于数据源连接状态、实际字段和明示假设。历史回测仅是历史软件研究结果，不是预测、实时成绩或真实账户收益。

## 集成状态

- **OpenBB：** 可选数据适配器；2026-12-02 的 NVDA 案例取得 250 条历史行情。Provider 状态仍是 `PARTIAL`，数据标记为 `REAL_RECONSTRUCTED`，复权方式未知。这些行情未经 PIT 认证，也没有再分发授权。
- **SEC EDGAR：** 使用官方申报接口；当前 NVDA companyfacts 请求因未配置联系 User-Agent 而未执行。
- **QuantStats：** 可选绩效分析工具，供本地诊断调用；它不提供行情，也不验证策略。
- **QuantConnect LEAN：** 隔离的本地 CLI 边界；需要用户自行安装 LEAN 和 Docker，准备审核过的项目及具备授权的数据。本 README 不宣称已经成功运行回测。
- **TradingAgents：** 提供绑定 v1.0.1 的 CLI 适配器，并且只有在精确验证运行环境后才允许提交。当前 WSL 检查受 `E_ACCESSDENIED` 阻塞，OAuth 和真实模型调用均未完成。
- **Danelfin：** 商业远程 MCP 适配器；需要授权凭证，可能需要付费套餐。它不是开源项目。
- **PyPortfolioOpt：** 可选 MIT 适配器；Case C 使用 250 条 `REAL_RECONSTRUCTED` 观测完成了一次计算。这证明计算路径可用，不构成 PIT 合格的投资研究。
- Qlib、VectorBT、FinRL 和 Riskfolio-Lib 已完成初步评估；在本候选版本中尚不能由 Alpha Mosaic 调用。

使用 `alphamosaic integrations` 和 `alphamosaic frameworks` 查看本机实时状态。软件已安装，不代表它已经被调用或结果已验证。

## 参与贡献

请先阅读 [CONTRIBUTING.md](CONTRIBUTING.md)、[SECURITY.md](SECURITY.md) 和[架构说明](ARCHITECTURE.md)。提交新适配器前，请核实上游维护和许可证、数据使用权、Python/runtime 接口、依赖隔离，并为端到端数据契约编写验证。基础安装应保持轻量，真实网络验收应显式启用。

欢迎提交 Issue 和贡献代码。请提供可复现输入，并区分 Fixture、重建历史数据和经验证的 Point-in-Time 数据。如果 Alpha Mosaic 对你有帮助，欢迎为仓库点 Star。

## 许可证

Alpha Mosaic 使用 Apache-2.0 许可证。上游软件与获取的数据分别受各自许可证和服务条款约束。本项目用于研究，不构成投资建议，也不是自动交易系统；不连接券商账户，不提交交易订单。
