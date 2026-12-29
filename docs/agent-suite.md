# AlphaMosaic · Agent Skills 与 MCP

[中文版接入](guide.zh-CN.md) · [English setup](guide.md) · [Windows](reference/windows-launcher.md) · [验证范围](../CURRENT_STATE.md)

The native connector installs **six Skills and three local stdio servers**. A Skill selects a workflow. A server supplies typed tools. The host provides the model and shows its own approval prompts. Every server in a project reads the same research home. No model key, background daemon or account connection is required.

## 从一个研究问题开始

在可信的研究目录下载 [0.8.0 接入包](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/alphamosaic-agent-0.8.0.pyz)，核对[校验清单](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/SHA256SUMS-0.8.0.txt)。准备好 uv，再执行以下命令。

```sh
uv run --no-project --python 3.12 python alphamosaic-agent-0.8.0.pyz --host all
```

只连接一个客户端时把 `all` 换成 `codex`、`claude` 或 `opencode`。检查输出中的 `project`、`research_home`、`hosts`、`skills` 和 `servers`，只信任你核对过的配置。随后打开该项目的新会话。Codex 用 `$技能名`，Claude Code 用 `/技能名`，OpenCode 可直接要求使用对应技能。先用 `alphamosaic-forward` 读取观察日历即可离线检查核验服务，无须下载行情。

| 任务 / Intent | 原生技能 / Native Skill | 示例请求 |
| --- | --- | --- |
| Screen or compare | [alphamosaic](../skills/alphamosaic/SKILL.md) | 比较 AAPL、MSFT 和 JPM，解释排名和最强反证，不冻结信号。 |
| Portfolio risk | [alphamosaic-risk](../skills/alphamosaic-risk/SKILL.md) | 沿用刚才的研究，等权时谁贡献的方差最多？ |
| Audit a study | [alphamosaic-review](../skills/alphamosaic-review/SKILL.md) | 核对这两份报告能否比较，保留差异，不联网或写笔记。 |
| Dataset experiments | [alphamosaic-lab](../skills/alphamosaic-lab/SKILL.md) | 用上次研究提出持有与趋势对照的两组成本情景，先给方案。 |
| Historical constituents | [alphamosaic-archive](../skills/alphamosaic-archive/SKILL.md) | 从已完成的完整历史成分研究核对 SPTR，把成本增至 30 bp 再按规则剔除最大贡献股。 |
| Prospective evidence | [alphamosaic-forward](../skills/alphamosaic-forward/SKILL.md) | 读取独立观察日历，说明还有哪些验证条件未满足。 |

## Verify the connection · 不用模型也能验收

[Pick a task and preview the prompt](https://sirizhao.github.io/alpha-mosaic/#skills) · [查看中文任务与服务分工](https://sirizhao.github.io/alpha-mosaic/zh/#skills)

From a source checkout, point the [protocol check](../scripts/agent_smoke.py) at a trusted project connected with the full six-Skill Codex setup. The test launches commands from that project's configuration. Use a directory you control. The first run may download dependencies. It does not request quotes or a model turn.

在源码仓库中，将示例路径替换为已接入 Codex 六个技能的可信项目。检查程序会启动该项目配置里的进程。首次运行可能需要下载依赖，无须提供模型密钥。

```sh
uv run --locked --no-dev python scripts/agent_smoke.py --project "/path/to/your/research-project"
```

For an offline Codex check, prepare Python 3.12 and the locked packages in a private uv cache first. Launch the host with `UV_OFFLINE=1` and the same `UV_CACHE_DIR`. The updated source connector uses [Codex stdio configuration](https://learn.chatgpt.com/docs/extend/mcp?surface=cli) to forward five variable names. It does not save their values. Missing dependencies should stop the check. This setting controls uv dependency resolution only.

离线验证前，先在私有环境准备 Python 3.12 和锁定依赖。启动 Codex 的进程要设置 `UV_OFFLINE=1` 并指向已准备的 `UV_CACHE_DIR`。新版源码安装器只在 uv 服务中列出 `UV_OFFLINE`、`UV_CACHE_DIR`、`UV_PYTHON_INSTALL_DIR`、`UV_PYTHON_DOWNLOADS` 和 `UV_LINK_MODE`，不保存变量值。该设置只约束 uv 获取依赖，不能代替宿主隔离。已发布的旧安装包不会自动获得此变更。

Observed on Windows with the 0.8.0 connector, omitting machine-dependent startup time / Windows 实测，省略本机启动耗时

```json
{
  "model_turns": "NOT_RUN",
  "live": false,
  "extended": false,
  "protocol": "2025-11-25",
  "tools": 10,
  "peer_servers": {"evidence": 4, "lab": 14}
}
```

| Probe | Expected behavior | What it establishes |
| --- | --- | --- |
| Initialize and list tools on each stdio connection | 10 + 4 + 14 distinct names | The three profiles start and do not shadow one another |
| Send a malformed ticker, then call `research_recall` | `INVALID_INPUT`, then `READY` | Input rejection leaves the service usable |
| Verify an absent report and read the calendar | `MISSING` and `automatic_unlock=false` | The review service preserves missing evidence and the calendar lock |
| List strategies and inspect plans | A populated list and `broker_enabled=false` | The local Lab exposes simulations with the broker disabled |

协议验证覆盖显式工具调用。模型能否主动选对技能、行情是否完整、策略是否有效，需要分别评估。若选择精简模式，检查命令也应追加 `--compact`，此时只检查研究服务。

## 三个独立进程 / Three local processes

| 服务 / Server | 数量 | 范围 / Scope |
| --- | ---: | --- |
| `alphamosaic` | 10 | Market studies, scenario replay, local notes and explicit paper observations |
| `alphamosaic-evidence` | 4 | Read-only verification of saved studies, registered rules and forward metadata |
| `alphamosaic-lab` | 14 | Local datasets, controlled experiments, plan jobs and reconciliation |

**研究**　`research_start`、`research_status`、`cancel_queued_job`、`research_evidence`、`research_scenario`、`research_note`、`research_recall`、`get_signal_history`、`get_forward_performance`、`evaluate_forward`。新研究可能联网。保存笔记、冻结和追加纸面观察仅限明确请求。

**核验**　`verify_study`、`compare_studies`、`archive_registry`、`forward_calendar`。此服务没有任务队列、取行情、写入、外部模型或解封工具。报告校验通过表示文件和编号一致，仍须另查数据资格。2–5 份不同报告以第一份为参照。输入摘要、截止时间、代码、成本或其他口径不一致时不计算差值。

**实验室**　`research_datasets`、`register_study_dataset`、`research_strategies`、`research_plans`、`research_experiments`、`plan_research`、`run_research_plan`、`research_plan_status`、`research_plan_report`、`reconcile_research_plan`、`run_research_experiment`、`compare_research_experiments`、`lab_job_status`、`cancel_lab_job`。最多三个策略和三个情景，总计至多六次，必须包含 realistic 成本。研究服务与实验室各有自己的任务队列和最近 128 项终态回执。

### Cross-server handoff

1. Start one study with `research_start`. Poll `research_status` by `job_id`. Use the returned **run ID** for evidence. Reuse it in follow-up questions.
2. Call `verify_study` from the evidence server. Check integrity, type, cutoff, input digest and evidence grade. A successful integrity check can still describe an incomplete study.
3. For a requested experiment on a completed market study, use `register_study_dataset` on the lab server. The resulting **dataset ID** binds all study tickers plus SPY prices. The transfer retains timestamps and flags and omits filings. It cannot convert a historical constituent run into a dataset, certify point-in-time coverage or turn a fixture into market evidence.
4. Inspect available strategies. Use `plan_research` to freeze the design, then `run_research_plan` only for requested execution. A job receipt acknowledges submission. Poll `lab_job_status` using its own job ID. Read `research_plan_report` by **plan ID**. Preserve failed or interrupted attempts. Only queued lab jobs can be cancelled. Reconciliation never retries a trial.
5. Quote run IDs, time, sources and limitations. A read-only review needs no new quotes, dataset writes, notes or freezes. Historical comparisons never authorize trades.

### 本机终端与 Agent 共用研究

用 Windows 启动器打开 **Agent 工作台**。选择记录或粘贴 32 位研究编号，点击“核验整份报告”。切换客户端和技能后即可复制任务。只查看或复制任务不会联系模型、登记数据或执行试验。要转入实验室，请明确选择“登记为本地价格数据集”，再打开 AI Research。登记回执保留本次研究编号、股票池和原始输入摘要。价格内容相同的多个报告可共用数据集。重新打开终端时，请按原报告再次选择股票池，或在工作台重新登记，避免将 SPY 的基准角色误作持仓。

In **Agent 工作台**, verify a study and copy a task into your trusted host. Explicitly register prices to carry the same basket and SPY into AI Research. A new terminal session requires selecting the original basket or repeating registration. Review the frozen plan before starting a simulation.

## 选择安装方式 / Installation choices

- **Default**　Rerun the same connector in the same folder to upgrade. Codex and OpenCode share `.agents/skills/`. Claude Code uses `.claude/skills/`. The configuration files are `.codex/config.toml`, `.mcp.json` and `opencode.json` or an existing `opencode.jsonc`. Existing managed hosts upgrade together. An edited managed file or a conflicting unmanaged entry aborts the update. Never commit machine-specific host configuration.
- **Compact**　Append `--compact` to switch the entire connected project to one native Skill and its ten tools. Run the connector again without this option to restore all six. For rollback to an older connector, disconnect with the current version first.
- **Disconnect**　Append `--host all --remove` to remove managed entries and keep research. OpenCode or another host can retain unrelated configuration such as a schema URL.
- **Windows**　Use `.\Windows\AlphaMosaic.cmd connect --host all --project "D:\Research"`. For that same workspace run `.\Windows\AlphaMosaic.cmd terminal --project "D:\Research"`. The default Windows project is independent of the folder containing the launcher.
- **Portable plugin**　[Download the plugin ZIP](https://github.com/SiriZhao/alpha-mosaic/releases/download/v0.8.0/alphamosaic-plugin-0.8.0.zip) or inspect [its manifest](../plugins/alphamosaic/plugin.json). Install the matching Python 3.12 wheel and make `alphamosaic` available on PATH. In a compatible client use [mcp.json](../plugins/alphamosaic/mcp.json) and the packaged Skills. The plugin pairs the original 39-tool full server with the four-tool evidence server. Its seven Skills are market-scan, stock-analysis, portfolio-research, strategy-evaluation, multi-agent-research, evidence-audit and experiment-plan. Use this separately from the native setup. Its optional external research calls require explicit authorization. Host-specific plugin installation and ChatGPT remote access remain `NOT_VERIFIED`.

### Manual stdio clients

Start each command as a separate process with an identical `ALPHAMOSAIC_HOME` (use the connector's `research_home` to share its work). Use `--profile full` by itself for legacy integrations. The evidence and lab profiles only support local stdio.

```sh
alphamosaic mcp serve --profile agent
alphamosaic mcp serve --profile evidence
alphamosaic mcp serve --profile lab
```

For a CLI cross-check use `alphamosaic verify-study RUN_ID` and `alphamosaic compare-studies RUN_A RUN_B`. The write operation `alphamosaic register-study-dataset RUN_ID` creates a local price dataset. Run `alphamosaic archive-forward` to read the prospective calendar. [Research inputs and restrictions](reference/archive-guide.md) · [Security](../SECURITY.md)
