# Windows 本机入口

解压整套 Windows 包后，双击 **AlphaMosaic.cmd**。也可以在包目录打开 PowerShell 执行下列命令。

```powershell
& .\AlphaMosaic.cmd
```

在其他目录工作时，把命令里的相对路径换成启动文件的完整路径，含空格时保留引号。首次安装需要 uv、Python 3.12 和受信任的依赖源或已准备好的 uv 缓存。缺少 uv 时，可执行 `winget install --id astral-sh.uv -e` 后重新打开终端。找不到解释器时，执行 `uv python install 3.12`。不需要激活开发环境。

启动器先核验交付文件、数据目录写入和安装代码，再检查本地数据集、策略、实验和已保存的研究索引。回环服务和页面入口均返回就绪后才打开浏览器。窗口会显示代码位置、数据位置、数据源设置、最近一份已核验市场报告和实际网址。保留窗口，结束时按 Ctrl+C。浏览器未启动时，复制窗口显示的本机网址。

| 入口 | 实际用途 |
| --- | --- |
| `AlphaMosaic.cmd` | 打开本机 Streamlit 工作区，可发起研究、查看报告 |
| `AlphaMosaic.cmd doctor` | 安装与数据检查。已安装不代表数据源联网可用 |
| `AlphaMosaic.cmd connect` | 默认给指定的 Codex 项目安装 6 个原生技能、3 个 MCP 服务。需要在对应项目中打开新会话 |
| `AlphaMosaic.cmd example` | 用默认浏览器打开包内历史研究示例。可以直接双击 `alphamosaic-research-0.8.0.html`，这条路径无需 uv 和 Python |

静态页只显示打包时固化的示例，不会同步本机研究、连接账户或提交研究任务。若文件关联异常，启动浏览器后将 HTML 拖入窗口。若执行 `& .\AlphaMosaic.cmd --offline example --no-browser`，控制台仅打印已校验的 HTML 路径，不启动服务。

## 第一次研究及离线复算

```powershell
& .\AlphaMosaic.cmd doctor
& .\AlphaMosaic.cmd cli study "AAPL,MSFT,JPM" --extended
& .\AlphaMosaic.cmd --offline terminal
```

默认市场研究可能只返回约 100 个交易日。样本不足 189 日时需要扩展历史，并复核实际返回的行数、价格口径和交易日。真实请求仍受供应商服务范围、许可和限流约束。

用已保存报告中的研究编号执行复算。以下命令保持佣金 10 bp，将单边滑点分别设为 10 和 20 bp。输入的是实际可用的美股研究编号。

```powershell
$id = Read-Host "研究编号"
& .\AlphaMosaic.cmd --offline cli study-report $id
& .\AlphaMosaic.cmd --offline cli study-scenario $id --slippage-bps 10
& .\AlphaMosaic.cmd --offline cli study-scenario $id --fee-bps 10 --slippage-bps 20
```

### 断网后重新打开

先在联网或依赖已缓存时用完整包运行一次 `doctor`。保留同一份解压目录、安装根、uv 和 Python 3.12。关闭原窗口，断网后执行以下命令。若之前指定过 `--project`，请在 `doctor` 和 `terminal` 后各加同一个项目路径。

```powershell
& .\AlphaMosaic.cmd --offline doctor
& .\AlphaMosaic.cmd --offline terminal
```

已安装环境通过核验时，复启无需重新下载依赖，也不需要原始 uv 下载缓存。首次安装、修复、卸载后重装、换版本和接入新宿主仍可能需要齐全的缓存。`--offline` 放在第一个参数位置，仅限制 uv 获取安装组件。查看和重算归档报告可离线进行。发起新的公开行情请求仍需要联网。若只想核对软件运行，请使用 `& .\AlphaMosaic.cmd --offline cli research-demo --sessions 100`。生成的数据明确标为 `FIXTURE`，不构成策略证据。

如出现 `NEED_TWO_DATED_10K_HISTORIES` 或 `MISSING_ANNUAL_FILINGS`，本次报告缺少可用的原始年报。只有具备真实且获授权的 SEC 联系身份时，才在当前用户进程中设置 `ALPHAMOSAIC_SEC_USER_AGENT` 并执行 `& .\AlphaMosaic.cmd cli study "AAPL,MSFT,JPM" --strategy filing_strength --extended`。这会建立一份新研究。请保留旧报告的缺失状态。不得用未来财报改写原快照。

## 与 Codex 使用相同的项目

完整接入安装[六个技能和三个服务](../agent-suite.md)，用 `& .\AlphaMosaic.cmd connect --compact` 可保留单技能与十个工具。重新运行不带 `--compact` 的连接命令可恢复完整套件。切换模式会同步影响同一项目中已接入的宿主。

默认项目位于 `%LOCALAPPDATA%\AlphaMosaic\Research`。直接执行 `& .\AlphaMosaic.cmd connect` 后，在 Codex 中打开该项目，以 `$alphamosaic` 调用原生技能。未选择项目时，所有默认入口按同一个项目位置计算研究目录。使用指定项目时，三条命令都传相同的绝对路径。

```powershell
$project = Join-Path $HOME "本机研究 项目"
& .\AlphaMosaic.cmd connect --project $project
& .\AlphaMosaic.cmd cli --project $project doctor
& .\AlphaMosaic.cmd terminal --project $project
```

- 连接默认只指定 Codex。可增加 `--host claude`、`--host opencode` 或 `--host all`。对已经由本程序管理的同一项目，重新连接会同步升级现有受管入口。遇到手改的受管内容或不归本程序管理的同名配置，连接器会停止并保留原文件。
- 数据默认保存在 `%USERPROFILE%\.alphamosaic\ide\workspaces\<项目哈希>\research`。移动项目会改变项目哈希。恢复旧项目时先用旧项目路径运行 `doctor --project`，对照实际研究目录。仅在有权限时，将已核验的单份完整报告复制到新研究目录的 `reports\<研究编号>`，并在新目录用 `study-report` 核验。不要覆盖同名目录。保留旧项目和旧报告。
- 显式设置 `ALPHAMOSAIC_HOME` 会改变终端与 CLI 使用的数据目录。若与项目目录不一致，连接器会提示先清除此进程级变量。可在新 PowerShell 窗口执行 `Remove-Item Env:ALPHAMOSAIC_HOME -ErrorAction SilentlyContinue`，不会删除磁盘文件。
- 如需历史成分研究，可在启动器旁放置 `archive.txt`，用 UTF-8 写入一行授权档案目录。绝对路径可直接使用，相对路径以启动器所在目录为准。环境变量 `ALPHAMOSAIC_ARCHIVE` 优先。确认档案目录后再运行 `connect`，让项目接入包记录相同位置。已有位置不同时会保留旧配置。档案存在不代表数据校验通过。
- 断开项目使用 `& .\AlphaMosaic.cmd disconnect --project $project`。如果接入时选择多种宿主，增加 `--host all` 可断开全部受管入口。研究资料保留。

## 错误、更新和回退

| 现象 | 处理 |
| --- | --- |
| `No such command 'terminal'` 或 `'study'` | 旧版 0.1.0 的 `doctor` 可以通过，但缺少上述两个命令。请直接使用包内启动器，并从诊断输出核对版本、解释器和导入目录 |
| 显示交付文件校验失败 | 用独立可信来源提供的 SHA-256 核验压缩包，再完整解压到新目录。不要改写清单来通过检查 |
| 依赖缺失、环境索引损坏 | 联网执行 `& .\AlphaMosaic.cmd repair`。离线缓存齐全时也可加前置 `--offline`。新环境校验成功后才切换，保留原目录 |
| 研究命令名称或选项错误 | 用 `& .\AlphaMosaic.cmd cli --help` 查看此版本支持的命令，或用 `& .\AlphaMosaic.cmd cli study --help` 查看研究参数 |
| uv 报错且尚未打印安装目录 | 在新窗口运行 `uv --version` 和 `uv python find --system 3.12`。检查用户级缓存、Python 安装路径和离线策略。可临时指定允许写入的目录，如 `$env:UV_CACHE_DIR = Join-Path $env:LOCALAPPDATA "AlphaMosaic\uv-cache"`。切换缓存后，离线首次安装需要重新准备依赖 |
| 研究目录不可写 | 检查当前用户权限和可用空间。可通过 `ALPHAMOSAIC_WINDOWS_ROOT` 指定新的用户安装目录。更换安装目录时，请显式指定原研究项目 |
| 端口占用 | 默认在 8501 到 8550 中选择可用端口。显式指定冲突端口时返回非零退出码。可执行 `& .\AlphaMosaic.cmd terminal --port 8561`。重复启动同一版本和数据目录会复用已就绪实例 |
| 启动窗口中断 | 监督进程消失时本次服务会关闭。重新运行同一包后用研究编号核对已保存结果。未完成任务须核对状态 |
| 需要检查日志 | 诊断文件位于安装目录下的 `logs`。每次运行显示独立文件位置。日志避开原始供应商响应、账户信息、用户路径和完整错误堆栈。控制台会显示本机目录，分享前请自行遮盖 |

启动器只在自己的子进程中隔离当前虚拟环境、`PYTHONPATH`、其他项目的 `uv.toml`、`.env`、`UV_PROJECT`、`UV_CONFIG_FILE`、`UV_FROZEN`、`UV_LOCKED` 等设置。它保留 `UV_CACHE_DIR`、`UV_PYTHON_INSTALL_DIR`、离线和网络代理等环境变量，不修改用户或系统环境。需要单位规定的证书或源时，请使用获准的环境变量配置。请勿把含令牌或个人路径的控制台内容原样转发。

### 升级和撤销

安装根默认为 `%LOCALAPPDATA%\AlphaMosaic`。升级前记下旧 `doctor` 输出的版本、解释器和研究目录，保留原安装包、原项目及研究资料备份。停止旧终端，将新版完整解压至独立目录。核验新版 `doctor` 和需要的 `study-report` 后，再按需连接宿主。

1. 要撤销时，先保存研究，停止本次 CLI 任务、终端和项目中的 MCP 会话。仅对本次已接入的项目和宿主执行 `& .\AlphaMosaic.cmd --offline disconnect --project $project`。如本次连接的是全部宿主，追加 `--host all`。原来没接入的项目跳过此步。
2. 从新版目录执行 `& .\AlphaMosaic.cmd --offline uninstall`。它会将**这一发布包**的已安装环境移至安装根的 `retired` 目录。研究、其他版本、连接器缓存和没有断开的连接都会保留。活动终端会阻止卸载。它不会释放备份的磁盘空间，也不会修改系统 Python、uv 或 IDE 全局设置。
3. 从旧版保留目录运行旧入口，先核对版本、研究位置及原报告。旧版可能无法解析新格式的报告，请保留原件。需要恢复原连接时，在原项目使用旧版接入包并重新打开会话。若只想恢复本版，回到完整新版目录运行 `doctor`，程序会用缓存或网络重建环境。请保留旧版本和 `retired` 中的备份，避免手改环境索引。

## 构建和复验

从开发源码目录构建已验证匹配的 wheel 及接入包后，再组装新目录。执行测试前准备好受信任的 uv 缓存，使用没有同名目录的独立路径。

```powershell
uv run --no-sync python scripts/build_windows.py --dist dist --output dist/Windows
uv run --no-sync python windows/acceptance.py --release dist/Windows --output runtime/windows-local-check
uv run --no-sync python -m scripts.windows_hosts --release dist/Windows --output runtime/windows-host-check
```

`build_windows.py` 核对接入包中的 wheel 字节和锁定基础依赖，导出含哈希的终端依赖并生成 `release.json`。该清单检测文件的意外变动，发布身份需要另外核实。`windows/acceptance.py` 可增加 `--previous` 和旧版同格式目录来验证升级与回退。它测试无参启动命令、端口、重复启动、中断、损坏与恢复。该检查禁用浏览器自动打开，页面交互另行验收。

`scripts.windows_hosts` 仅在隔离项目中发起控制协议调用，不发模型提示。可传 `--snapshot` 和 `--snapshot-sha256`，分别指定授权的已完成三股研究目录和其 `sha256.json` 文件的可信 SHA-256，核对七类证据、跨版本重算、临时笔记与原始报告不变性。增加 `--live` 才通过 Codex 显式请求扩展历史。程序检查真实项目接入配置、工具数量、HTTP 鉴权和排队取消。结果写在所选输出目录下的 `result.json`。宿主发现和显式调用不能证明语言模型会自动选择 Skill。

要复核单边 15、20、30 bp 的持仓与成交，在源码目录中使用同一交付包安装的解释器。以下命令中的输入限定为已核验、未冻结、原始价格口径且不含公司行动事件的市场研究。请先从独立可信记录核对快照摘要。

```powershell
$doctor = & .\dist\Windows\AlphaMosaic.cmd --offline doctor | ConvertFrom-Json
$snapshot = Read-Host "已核验研究目录"
$pin = Read-Host "sha256.json 的 SHA-256 小写摘要"
& $doctor.python -I .\scripts\windows_replay.py --snapshot $snapshot --snapshot-sha256 $pin --output runtime/windows-replay
```

复核器拦截 Python 套接字连接与域名解析。逐单核对收盘决策、下一 XNYS 开盘、成交与未成交数量，从原始开盘价重算费用和滑点，再核对每笔现金流水、收盘持仓、净值、回撤及双边换手。双边换手取每日买卖成交额之和除以当日开盘前组合市值与现金之和，再跨日相加。独立窗口按原合约重置资金，与连续账户分开。

摘要按股票列出毛盈亏和净盈亏。与 15 bp 对照时，终值差等于成交数量及持仓路径变化造成的毛盈亏差，减去额外执行成本。该等式用于核对账本，不能证明策略有效。结果包括 `daily.csv`、`positions.csv`、`fills.csv`、`windows.csv` 和摘要。存在未成交记录时另附 `unfilled_orders.csv`。输出目录下的 `private` 是仅供本人核验的研究副本，不要提交或转发。
