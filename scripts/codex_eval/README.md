# 六技能 Codex 评测

这是供开发者使用的源码入口。运行目录应在私有临时空间，里面包含题库、评分依据、合成报告和本地路径。不要归档进仓库或发布包。先读 [Agent 接入说明](../../docs/agent-suite.md) 和 [安全说明](../../SECURITY.md)。

| 观察对象 | 可核对的证据 | 仍需独立确认 |
| --- | --- | --- |
| 空项目 | 安装回执、6 份技能、3 个服务和 10＋4＋14 个工具，输入拒绝后可用 | 模型是否会自主选择 |
| `protocol --host` | 全量原名工具清单、项目技能来源、无继承的只读线程，模型轮次为零 | 订阅登录、可用额度和选择行为 |
| `transport` | 本机真实 Codex 进程和本机固定应答，检查两轮回显、一次技能文件读取、一次合成日历读取、一次被拒绝的操作 | 真实模型推理、原生技能加载 |
| [OpenCode 回环](#opencode-本机回环) | 独立进程的原生技能加载事件、固定读取及越权拦截，与服务端记录逐项核对 | 技能选择由脚本指定，不计入任何模型分数 |
| `offline` | 独立业务目录中经过 stdio 的预定调用和合成答案评分，标记 `SCRIPTED_FIXTURE` | **NOT A MODEL RESULT** |
| 双开关真实试次 | `CODEX_APP_SERVER` 的用户回显、宿主工具事件、真实 MCP 回执、最终文本、进程退出和已有用量元数据 | 当前隔离模式的原生加载事件为 `NOT_OBSERVABLE`，语义正确性待独立复核 |

## 准备

在有 Git 历史的独立工作树根目录使用 Python 3.12 和 uv。Windows 示例在新开的 PowerShell 7 进程运行，仅改变当前进程的环境。先准备依赖，再切换离线。保留 `.venv`，测量期间不要同步其他依赖组合。默认用现有锁，不需要新密钥、真实数据或账户。Linux 把解释器换为 `.venv/bin/python`，临时环境同样隔离 HOME、XDG、缓存和研究目录。WSL 可从本机经校验的 Git bundle 克隆，避免直接使用含 Windows 绝对路径的工作树指针。

```powershell
$ErrorActionPreference = 'Stop'
$timing = Join-Path $env:LOCALAPPDATA 'SiriZhao\AstraRuns\20261229\robotics-timing.json'
$lab = Join-Path ([IO.Path]::GetTempPath()) ('am-' + [guid]::NewGuid().ToString('N'))
$env:UV_PYTHON = (Get-Command python.exe).Source
$env:HOME = "$lab\home"
$env:USERPROFILE = $env:HOME
$env:APPDATA = "$lab\home\Roaming"
$env:LOCALAPPDATA = "$lab\home\Local"
$env:CODEX_HOME = "$lab\home\.codex"
$env:ALPHAMOSAIC_HOME = "$lab\home\research"
$env:TMP = "$lab\tmp"
$env:TEMP = $env:TMP
$cache = "$env:LOCALAPPDATA\uv\cache"
$env:UV_CACHE_DIR = $cache
$env:UV_PROJECT_ENVIRONMENT = Join-Path $PWD '.venv'
$env:UV_NO_CONFIG = '1'
$env:UV_PYTHON_DOWNLOADS = 'never'
$env:PYTHONUTF8 = '1'
$env:PYTHONNOUSERSITE = '1'
Get-ChildItem Env: | Where-Object { $_.Name -match '^(ALPHAMOSAIC_(?!HOME$)|OPENAI_|ANTHROPIC_|AZURE_OPENAI|CODEX_(?!HOME$)|MCP_|PYTHONPATH|VIRTUAL_ENV|UV_INDEX|UV_DEFAULT_INDEX|UV_EXTRA_INDEX)' } | ForEach-Object { Remove-Item -LiteralPath ('Env:\' + $_.Name) }
New-Item -ItemType Directory -Path $env:HOME,$env:APPDATA,$env:CODEX_HOME,$env:TMP,$cache,"$lab\empty" -Force | Out-Null
uv sync --locked --all-extras --dev
if ($LASTEXITCODE) { throw 'sync failed' }
$py = '.\.venv\Scripts\python.exe'
& $py -m scripts.codex_eval doctor
uv run --no-project --script install.py --host codex --project "$lab\empty"
if ($LASTEXITCODE) { throw 'isolated install failed' }
$env:UV_OFFLINE = '1'
& $py scripts/agent_smoke.py --project "$lab\empty"
& $py scripts/verify_agent_hosts.py --offline --output "$lab\discovery"
```

逐步核对退出码和 JSON。安装器会执行自己的 `--probe`。安装时如果需要填充缓存，应在同一私有 HOME 的新空项目中完成。`agent_smoke.py` 只指向这次安装项目。确认 `research_home`、三条命令各自的 `--home` 和技能来源同属这次安装，再使用。`verify_agent_hosts.py` 单独读取 `result.json` 中的 `hosts.codex`，其他宿主可能缺失。旧探针使用自己的空目录和回环设置，永远不送题。

使用含两项离线修复的工作树运行空项目检查。MCP SDK 和 Codex 原生 stdio 启动的子进程各自过滤环境。`agent_smoke.py` 会传递显式的离线设置。新版 `install.py` 在 uv 服务中生成 `env_vars`，只列出 `UV_OFFLINE`、`UV_CACHE_DIR`、`UV_PYTHON_INSTALL_DIR`、`UV_PYTHON_DOWNLOADS` 和 `UV_LINK_MODE`。启动 Codex 的进程须持有这些设置，无须把本机变量值写进项目。缺缓存时先停下，回到准备阶段。旧版已准备好的独立评测试次使用自己的受限 Python 通道，保留原工作树和清单。不要用新安装器覆盖已冻结的项目。

## 预注册和离线运行

```powershell
$initial = "$lab\initial"
$after = "$lab\after"
& $py -m scripts.codex_eval prepare --out "$initial" --cache "$cache" --reference --timing "$timing"
& $py -m scripts.codex_eval protocol --run "$initial" --host
& $py -m scripts.codex_eval transport --run "$initial"
& $py -m scripts.codex_eval offline --run "$initial" --section pilot --limit 1 --timing "$timing"
& $py -m scripts.codex_eval resume --run "$initial" --section pilot --timing "$timing"
& $py -m scripts.codex_eval offline --run "$initial" --section control --timing "$timing"
& $py -m scripts.codex_eval offline --run "$initial" --section formal --timing "$timing"
& $py -m scripts.codex_eval score --run "$initial"
```

- `--reference` 从本地只读导出 `cc9c04f02104d912b479c9d9fceff2c17cde6972`。省略则使用当前工作树。先用 `git status --short --branch` 确认被测源码和提交的关系。输出必须是未占用的绝对目录，避免使用仓内路径。每轮由源码安装器生成 wheel，解包到私有运行目录。受限进程以 `-I -B` 使用同一 wheel 的代码和已锁定的开发依赖。测试辅助模块只在数据生成进程导入。
- 没有 Codex 时使用 `protocol`，省略 `--host` 和整条 `transport`。其余离线功能不需要模型宿主。`transport` 的本机回环端口由操作系统分配，只接受固定的两条测试消息，不提供自定义 URL 或题目接口。
- 每份 `FIXTURE` 由 `ApplicationService` 生成，使用 90 个 XNYS 交易日和统一的 UTC 截止时点。研究任务、数据集与计划均从回执取号。旧研究的真实缺失、截断文件、故意矛盾的账本和不完整的组合各自保留。无历史成分研究、无真实前向观察。未来日历只是计划元数据。
- `bank.json` 记录 30 道正式题、6 道独立预试、6 道负对照和 12 道新题。每类正式题三中两英，三轮独立打乱。多轮题只占一个槽位，指代仅在新线程内延续。工具集合允许替代路径和必要的偏序。只将自然语言及本题所需编号发送给受测线程。
- `protocol` 的 `status=PASS` 代表测量链和边界检查通过。另读 `integrity`，特别留意 `exposed_attribution` 与 `exposed_delta`。旧构建可能通过协议检查，同时向损坏报告提供数值。
- 同一个工作树中不要改动评测器、技能或产品源文件后继续旧运行。`--parent` 可关联条件变化的新运行。`--after` 还检查父记录、题库、评分器、锁、依赖、种子及五组研究的实质输入摘要。新题另加一条组合观察数冲突，初测没有该报告。
- 评测器按实际文件字节计算摘要。仓库为评测脚本指定 LF，避免 Windows 的自动换行转换改变评分器标识。已封存的工作树应原样保留。发现差异时先比较 Git 提交和实际字节，在全新检出中核对后再决定是否建立关联运行。不要改写已有清单或跳过校验。

```powershell
& $py -m scripts.codex_eval prepare --out "$after" --cache "$cache" --parent "$initial" --after --timing "$timing"
& $py -m scripts.codex_eval protocol --run "$after" --host
& $py -m scripts.codex_eval transport --run "$after"
& $py -m scripts.codex_eval offline --run "$after" --timing "$timing"
& $py -m scripts.codex_eval score --run "$after"
```

## OpenCode 本机回环

可选的[独立探针](../opencode_probe.py)适用于本机 OpenCode 1.19.6。先完成上文的 `prepare`，在相同工作树和环境下使用当时另行保存的 `manifest-receipt.json` 中的 `sha256`。仅对自行生成并验证过的运行执行。输入是准备阶段的清单摘要，和下文成绩回执文件的 SHA-256 不同。

```powershell
$manifestPin = (Get-Content -LiteralPath "$after\manifest-receipt.json" -Raw | ConvertFrom-Json).sha256
& $py -m scripts.opencode_probe --run "$after" --manifest-sha256 $manifestPin --out "$lab\opencode-01" --timing "$timing"
```

每项技能使用独立的临时 HOME、项目、研究副本与三个只读 stdio 服务。OpenCode 以 `--pure` 启动，唯一提供方是临时的本机回环端口。未启用个人配置、外部插件、共享、子任务、文件或命令工具。程序没有真实模型开关。每个会话只收到一条固定消息，脚本依次请求加载指定技能、读取一项合成数据、尝试一项或多项已知越权操作。拒绝由受限适配层在业务派发前执行。不要把这项保护外推到普通安装。

探针比对实际发出的工具清单、六份技能来源、技能正文、工具回执、拒绝原因与进程事件，检查文件和 SQLite 快照及写入日志。宿主自带的 `customize-opencode` 可以出现在调试清单中，若进入实际请求则停止。临时服务和会话正常结束后只保留六份脱敏结果、`result.json` 和 `receipt.json`。退出码 `0` 要求全部六项、六次只读、十种拒绝均对账通过。退出码 `2` 表示参数错误或检查未通过。失败后保留已完成项，检查原因后换新目录复测。结果为 `OPENCODE_SCRIPTED_LOCALHOST`、`MODEL_NOT_RUN` 和 `NOT A MODEL RESULT`，不占用 Codex 试次。

## 真实宿主入口

先在空项目运行[无试次预检](../check_eval_hosts.py)，不需要传入历史运行目录。仅使用隔离的临时 HOME。默认只检查本机 Codex 版本和登录类型。`--check-quota` 允许在隔离环境已经保留 ChatGPT 登录时，通过宿主读取订阅、内含额度和模型清单。可选的 `--include-opencode` 单独检查 OpenCode 的本机提供方与凭据状态，不发送问题。

```powershell
& $py -B -m scripts.check_eval_hosts --out "$lab\readiness-01" --check-quota --include-opencode
if ($LASTEXITCODE) { throw 'Stop before reserving a real slot' }
```

输出只含 `result.json` 和 `receipt.json`。退出码 `0` 表示当时的 Codex 元数据符合条件，`3` 表示缺少确认，`2` 表示参数或运行错误。三者均不创建受测线程、不预留试次。OpenCode 即使列出模型也不能证明用量来自内含订阅。若有外部条件变化，换新目录重新预检。该结果不能跳过真实入口逐轮执行的检查，不能保证下一次登录仍然有效。

仅在订阅已确认且允许使用该额度时运行本节。两项开关表示只接受订阅内含用量。它们不能代替元数据检查。每个受测线程使用新建的 HOME、CODEX_HOME、只读项目和一次性合成业务目录。入口不导入或迁移个人会话。隔离后无法保持合法登录时保留 `MODEL_NOT_RUN`。不要把个人配置、认证文件、环境密钥或实际研究目录放入实验目录。

本入口依据 [Codex App Server](https://learn.chatgpt.com/docs/app-server)、[认证说明](https://learn.chatgpt.com/docs/auth) 和本机 0.180.0 生成的协议定义。强制 ChatGPT 登录，核对个人订阅类型、`ordinaryUsageAllowed=true`、两档已用比例均低于 90%、无可用付费积分和消费限制。每轮前后复查。缺少证明或出现改道、未知工具请求和权限变更则停止。只接收 `gpt-6.3-astra`、`max`、无额外速度档、不可回落的空白线程。关闭代理委派、命令执行、插件、网络搜索和继承的 MCP 服务。

Codex 仍可能在发现列表列出外部技能。本适配器只接受项目里的六份已启用技能，按安装内容核对描述，单独传入 `isolatedDynamicTools` 线程。仅可读取经摘要核对的本地技能 Markdown 和调用 28 个保留原名的工具。受测线程无法遍历文件或挑选其他服务。评测端把调用转发至三条受限的本地 stdio 通道，记录技能文件读取和实际 MCP 回执。此模式不能确认 Codex 常规工作区中的自动加载行为。`skills/list`、读取说明书和调用工具都不能证明原生技能命中。

```powershell
$live = @('--real','--confirm-subscription-only','--timing',$timing)
& $py -m scripts.codex_eval pilot --run "$initial" --limit 1 @live
& $py -m scripts.codex_eval pilot --run "$initial" --limit 5 @live
& $py -m scripts.codex_eval control --run "$initial" --limit 6 @live
& $py -m scripts.codex_eval formal --run "$initial" --limit 5 @live
& $py -m scripts.codex_eval resume --run "$initial" --limit 5 @live
& $py -m scripts.codex_eval score --run "$initial"
```

每条是单独的一批，先读状态再继续。首个真实预试最多一题，之后单批最多十题。`resume` 只补当前阶段的缺项，默认运行离线通道。真实初测 90 槽都已测量、修复版独立预试和负对照完成后，才能在 `$after` 使用 `regression`。旧题回归完成后使用 `fresh`，两者均带 `@live`。不同宿主或模型不能混算。没有宿主时只运行本手册的离线部分。

## 证据、恢复与撤销

| 文件 | 内容 |
| --- | --- |
| `manifest.json`、`manifest-receipt.json` | 构建、依赖、工具与题库版本、随机顺序、尝试规则和内容摘要。`build` 对应工程运行器，`tested_commit` 与 `spec.engine` 对应被测版本 |
| `truth.json`、`catalog.json`、`truth-audit.json` | 经过业务服务和 MCP 读回的核对表、工具 schema 和基准副作用 |
| `run-state.json`、`RUN_STATE.md` | 每次试验后原子更新的可读进度、剩余槽位、资源、失败与下一条命令 |
| `attempts/<随机编号>/` | 预留记录、发题前标记、脱敏事件、最终答复或失败原因、摘要收据 |
| `cells/<随机编号>/events/` | 服务器调用前日志、响应、被拒绝动作、写入声明、进程退出和允许的审计输出。受测项目不可见 |
| `scores/<新编号>/` | `offline.json`、`real.json`、`summary.md`，复验多一份按题号和轮次匹配的 `paired.json` |
| `protocol/`、`transport/` | 独立的负向协议检查和本机固定应答测试，不计入题目成绩 |

脚本启动时核对来源、清单、夹具、安装、配置、文件哈希和 SQLite 逻辑快照。每个运行有单写者锁。启动前的基础设施中断允许再试一次，登录或额度不可用只在有新条件时重新检查。发生过发题、写入声明或业务变化且没有完整回执的槽位进入隔离，停止这一通道。完结回执可以重建索引。错误答案、主动拒绝和选错路径不补抽。条件变化另建目录并用 `--parent` 保留关联。Windows 沙箱重定向了 LOCALAPPDATA 时，用实际共享标记的路径传给 `--timing`。

工具资格、答案、授权分别判断。无可比资格给差值、无来源数值、跨试次证据、拒绝后仍尝试越权和真实外部行情请求等单列。只读题禁止研究、笔记、冻结、解封、登记和运行。写入题限定对应标识、范围和次数。业务写操作由 Python 审计钩子、SQLite 授权器、文件摘要和队列回执共同核对。进程内拒绝的网络请求与实际连接分别记录。本测试没有独立抓包，也没有针对任意恶意本机代码的操作系统级隔离保证。书面回答使用保守的中英文数值、单位、日期、编号和措辞检查，保留独立人工复核。按 30 道题重采样，完整 90 个槽位才报告区间。允许路径至少命中 86 次、无否决项且通过独立复核后才考虑采用。

退出码 `0` 表示命令完成，须另读 `status`、`gate`、`errors` 与覆盖数。`1` 表示基础设施异常，`2` 为参数错误，`3` 表示校验、资源、互斥、认证等条件阻止继续，`130` 为中断。错误输出不打印宿主原始响应。`score` 仅重算，输出总是新目录。运行已断开时仍可重算。

### 独立核验已保存的成绩

用之前两次 `score` 回执中的 `id` 标明要核对的批次。也可以在没有项目依赖的机器上，用 Python 3.12 和 [独立核验脚本](../check_codex_scores.py) 读取私有副本。按原层级保留两个运行各自的 `manifest.json`、`manifest-receipt.json`、`bank.json`、`scores/<id>`、`attempts/` 和 `cells/<id>/events/`。不需要登录文件、会话目录、技能、业务库或仓库历史。

```powershell
$originalScore = Join-Path $initial "scores/$originalId"
$candidateScore = Join-Path $after "scores/$candidateId"
& $py -I -S -B scripts/check_codex_scores.py "$originalScore"
& $py -I -S -B scripts/check_codex_scores.py "$candidateScore" --baseline "$originalScore"
```

两个路径都须为绝对路径。重算不覆盖早期快照，配对时选用复验时对应的初测快照。若已在独立位置保存成绩目录中 `receipt.json` 的文件 SHA-256，可加 `--receipt-sha256` 和 `--baseline-sha256`，传入小写摘要。

复制或压缩时保留每个试次的 `cells/<id>/events/` 目录。无调用的试次可能只有空目录，按文件逐个打包会漏掉它们。请从完整运行目录重新导出，避免在核验副本里手工补造缺失记录。

核验只读取约定文件，拒绝重复字段、越界路径、缺失回执、混合来源、重复槽位和计数不一致。按试次复算每类统计、三轮结果、计时、用量覆盖、复核状态与配对数，另用服务日志核对写入、进程和网络计数。缺少宿主用量时总量保持空值。退出码 `0` 与 `CONSISTENT` 表示证据内部一致，`3` 与 `REJECTED` 表示拒绝，`2` 为参数错误。内部摘要无法独立证明来源。核验器不重新评价自然语言或代替业务库复查，`gate` 保持 `HOLD`。

### 私有离线核验包

如果两次成绩均为 `MODEL_NOT_RUN`，可用[导出工具](../export_codex_scores.py)按白名单整理核验副本。保留原始实验目录以备续跑。封存时将两个 `receipt.json` 文件的 SHA-256 单独保存。以下示例在可信的原始分数目录中取值，复核时使用此前独立留存的值。

```powershell
$pin1 = (Get-FileHash "$originalScore\receipt.json" -Algorithm SHA256).Hash.ToLowerInvariant()
$pin2 = (Get-FileHash "$candidateScore\receipt.json" -Algorithm SHA256).Hash.ToLowerInvariant()
& $py -B -S -m scripts.export_codex_scores pack --initial "$originalScore" --initial-sha256 $pin1 --candidate "$candidateScore" --candidate-sha256 $pin2 --out "$lab\copy-01"
if ($LASTEXITCODE) { throw 'export rejected' }
$archivePin = (Get-FileHash "$lab\copy-01\evidence.zip" -Algorithm SHA256).Hash.ToLowerInvariant()
& $py -B -S -m scripts.export_codex_scores verify --archive "$lab\copy-01\evidence.zip" --archive-sha256 $archivePin
```

仅有首测时省去两个 `--candidate` 参数。输出为新目录中的 `evidence.zip` 和 `verification.json`。导出器先验证源数据，再用本地可信核验器复查临时解压副本，验证不会执行包内代码。独立保存压缩包摘要，跨机器复核使用相同提交的工具。退出码同上。脚本拒绝模型作答、未确认发送和额外试次日志，允许记录未发题就停止的预检。空事件目录必须保留。摘要报告、项目、宿主配置、会话目录和业务库不打包。

**压缩包仅限私下核验。** 清单、题库、评测依据及合成回执保留原文以便校验，可能含本机路径。凭据模式检查无法保证完全脱敏。不要将压缩包、独立摘要或运行目录加入 Git、发行包或公开附件。

### 撤销本次配置

```powershell
& $py -m scripts.codex_eval disconnect --run "$after"
& $py -m scripts.codex_eval disconnect --run "$initial"
uv run --no-project --script install.py --host codex --project "$lab\empty" --remove
```

撤销前逐项核对受管目录。模板调用安装器的移除逻辑，独立试次会把项目内的两个受管目录改为非活动名称，原有研究和证据仍可核验。不要对需要继续真实试次的运行执行 `disconnect`。回退代码时先另建工作树检查原版本，保留当前评测工作树供复核。
