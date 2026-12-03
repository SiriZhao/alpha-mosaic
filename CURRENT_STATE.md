# Current state (2026-12-03)

## Alpha Mosaic v0.3.0-rc1 publication pass

The isolated `release/v0.3.0` worktree contains the reviewed release
documentation commit `3120134a48dbd2ad98bb872a57ef4374b19ea7c8`. The remote branch remains at
`b1cd1695cd59ca8abfe0b19fa1dfbb4e2a00fdc3` because the local Git credential
helper reports an invalid GitHub CLI token. Draft PR #7 targets `main` and
currently evaluates the remote predecessor. PR #6 remains the open Draft
v0.2.0 predecessor and was not merged or closed. The dirty root worktree and
all parallel worktrees remain untouched.

- The elevated Python 3.12 regression passed **502 tests** with four existing
  `exchange_calendars`/NumPy deprecation warnings. Ruff, Pyright, lock check,
  local 37-tool MCP smoke, five-Skill validator, plugin validator and staged
  secret scan passed.
- The final local artifacts are `dist/alphamosaic-0.3.0rc1-py3-none-any.whl`,
  `dist/alphamosaic-0.3.0rc1.tar.gz` and `dist/SHA256SUMS.txt`. Their hashes
  are `01ab856900404145ed27b5c30193f152d3d0018ff4d3d8c24bc64a3c6cc4bad0`
  and `205a94619b46bbf0ef7fdc71308461fb696103c3d74239aaf04e1dd675368567`.
- The remote CI run `47069481358` passed all four platform and quality jobs on
  remote predecessor `b1cd169`. It is not evidence for the unpushed local
  commit. `pip-audit` could not reach PyPI through the configured proxy.
- No `v0.3.0-rc1` tag or GitHub Release exists. TradingAgents WSL2 execution,
  OAuth, SEC EDGAR and remote ChatGPT MCP remain unverified.

# Current state (2026-12-01)

## Alpha Mosaic v0.3.0-rc1 integration candidate

The isolated worktree is `release/v0.3.0` at the Foundation line `6a533ed`,
which contains the v0.2.0 candidate base and commit `d265f5f`'s external-agent
foundation. The dirty root checkout and the two source worktrees remain
untouched. Readiness changes were selectively copied into this worktree after
review. No merge, tag, push, PR close, or release action occurred.

- Added the version-bound TradingAgents v1.0.1 CLI adapter, fixed-command
  worker bridge, NDJSON event parser, SQLite task identity/evidence store,
  external registry wiring, five MCP lifecycle tools, the
  `multi-agent-research` Skill, and an optional PyPortfolioOpt adapter.
- Durable tasks record request/config hashes, framework version, lifecycle
  timestamps, terminal state, result reference, exit code, raw-output hash,
  sources, missing citations, usage and unknown events. Active rows are fenced
  as `INTERRUPTED` after restart and are never automatically retried.
- TradingAgents submission requires a discovered and exact `1.0.1` CLI before
  starting a worker. Current WSL probing returns `E_ACCESSDENIED` and no CLI or
  model call was made. Earlier proof evidence records Ubuntu 24.04.5, Node
  26.13.1, npm 11.20.0 and the official v1.0.1 source/package audit, but no
  OAuth login or authenticated NVDA run.
- Real OpenBB/Nasdaq acceptance run `reports/acceptance/20261201T104316Z` read
  20 NVDA historical bars. The result is `REAL_DATA` with `HISTORICAL` and
  `RECONSTRUCTED` evidence, while provider health remains `PARTIAL` and
  `data_validated=false`. SEC EDGAR remains `NOT_CONFIGURED` because no valid
  contact User-Agent was supplied.
- PyPortfolioOpt is optional and locked as `1.6.0`; the current environment
  only proves adapter presence and the absence-safe path. No portfolio result
  is described as real investment research.
- The completed elevated full regression passed **502 tests** with four existing
  third-party `exchange_calendars`/NumPy deprecation warnings. The final source
  targeted regression passed 25 Agent/Foundation/MCP tests after later type and
  case-evidence edits. Ruff and Pyright passed again.
- `uv lock --check` passes with the updated `0.3.0rc1` project metadata and
  portfolio extra. Ruff, Pyright, wheel/sdist, MCP smoke and Skills/plugin
  validators remain final delivery gates.
- Clean wheel verification passed from a fresh Python 3.12 environment with
  optional packages absent. The installed package completed the offline
  experiment, typed cash benchmark, frozen plan, payment, RAW-weekly and
  reconciliation checks.

# Current state (2026-11-30)

## External Agent integration foundation (2026-12-01, isolated continuation)

Work is isolated on `codex/external-agent-foundation-20261201`, based on the
verified `release/v0.2.0` remote HEAD `10ad82483c244c5c55ac9c6d395b3105a5a1d2ef`.
The root checkout and release candidate worktree were left unchanged. PR #6
remains OPEN; no merge, tag, or release action occurred.

- Added a typed external adapter lifecycle and registry, fixed-maturity
  observations, a bounded worker supervisor, generic NDJSON transport,
  research evidence/provenance records, and a minimal multi-adapter
  orchestration collaborator. Existing `ApplicationService`, integration
  inventory, domain evidence, report stores, and persisted experiment lifecycle
  remain authoritative.
- Added 13 UNIT_TEST/FIXTURE_INTEGRATION tests. Full Python 3.12.10 regression:
  **491 passed**, 4 existing `exchange_calendars`/NumPy deprecation warnings,
  0 failures (183.62 seconds). Ruff passed. Pyright passed for `src`, `tests`,
  and `scripts` with 0 errors, warnings, or information.
- Isolated wheel and sdist build succeeded. The wheel contains all six new
  runtime modules. A wheel-target install and MCP smoke loaded the installed
  package, listed 32 tools, and observed `RESEARCH_ONLY` with broker disabled.
  Baseline environment dependencies were used for that smoke; this was not a
  fresh dependency-resolved environment.
- Local MCP/source smoke and fixture subprocess checks are engineering
  evidence only. No TradingAgents, OpenBB, LEAN, model, OAuth, network, or paid
  provider call was made. The TradingAgents-specific parser remains deferred
  pending Sol's real sanitized event sample.
- Worker defaults enforce bounded concurrency, active task quota, wall
  deadlines, output size, selected environment keys, output redaction, and
  process-tree cancellation. Cross-platform memory/CPU/filesystem sandboxing
  and durable worker task storage are not implemented.
- Sol's readiness worktree currently modifies Skills, MCP server, CLI, two
  scripts, and lifecycle/MCP tests. This branch adds separate modules and a
  new test file; no path overlap was found. See
  `reports/EXTERNAL_AGENT_INTEGRATION_FOUNDATION.md`.

## v0.2.0 Agent-native release candidate status

The candidate branch is `release/v0.2.0`, based on the `parameter-ui-20261106` line, including its three subsequently observed opening-evidence/cash-risk commits, plus two November 30 replay fixes. The two commits unique to `main` were inspected and merged: the README is replaced by the new bilingual Agent-native presentation, the shared CI matrix is retained, and the main-only brand SVG is preserved under `docs/assets/`. The checkout is Windows / Python 3.12.10. The corrected product position is **Agent-native Quantitative Research Hub**: Skills and MCP are primary; CLI and Streamlit remain developer tools. The release candidate is pushed on `release/v0.2.0`; PR #6 remains open as Draft. Check the PR for the exact remote head and latest checks. No v0.2.0 tag or formal release exists.

- Full regression after analytics-comparison integration: **478 passed**, zero failures, using repository-local pytest/TEMP paths; four third-party NumPy `DeprecationWarning` messages remain. Coverage: 82.5% overall; 90.7% across backtesting/factors/portfolio/evaluation, and 91.0% for service/contracts. MCP coverage is 66.1%, integrations 69.0%. Ruff passed; Pyright reported 0 errors, 0 warnings, 0 information.
- Local MCP: initialize, list **32 tools**, invoke `get_system_status`; broker remains disabled. The `run_backtest` schema exposes optional `compare_analytics`. Skills validator confirms all four Skills refer to registered MCP tools.
- Independent analytics integration: `run_backtest(compare_analytics=true)` now runs Alpha Mosaic reference metrics and QuantStats over the same canonical replay; PaperReplay remains the sole execution/accounting engine. A 140-session FIXTURE parity run had matching fills/sessions/config, NAV difference 0, and common metric differences at floating-point precision. No market-performance inference is made.
- Package: wheel and sdist built as `0.2.0`; wheel includes four Skill files and both plugin manifests, and sdist includes bilingual READMEs and integration docs. A fresh isolated Python 3.12 wheel install and CLI/MCP smoke completed; `doctor` reported research-only mode and no broker.
- External validation: OpenBB/Nasdaq real-history request returned no bars and the direct public endpoint returned HTTP 403; no fixture was substituted. No live cross-framework result was produced. TradingAgents is explicitly stale/incompatible; Danelfin has no authorized credentials; LEAN and other candidate frameworks were not run.
- Hosted CI run [46459167989](https://github.com/SiriZhao/alpha-mosaic/actions/runs/46459167989) passed on candidate head `0d40f13`: **478 tests passed**, all quality/build/dependency/secret gates, and Windows, Linux, and macOS core-platform jobs. The candidate branch currently contains only subsequent documentation/state edits; the source code and package build inputs are unchanged. ChatGPT remote connection and release publication remain **PENDING/NOT_VERIFIED**. Existing browser captures are fixture-only local evidence.
- Security: `pip-audit` found no known vulnerabilities in the lock-exported dependency set or the clean wheel environment after updating its bootstrap pip to 26.3. The local Alpha Mosaic wheel is not published on PyPI and is excluded from that database lookup. This does not establish safety on unscanned platforms or future dependency states.

The full historical project record follows; its dated statuses remain historical and must not be read as current CI or provider verification.

## Branch reconciliation addendum (2026-11-30)

- The release head contains `main`, the stacked integration/continuation/data-quality/Renaissance/parameter-UI lines, including PR 1 through PR 5 changes. All five historical PRs remain open; PR #6 is their consolidated Draft candidate.
- `codex/batch5-alpha-validation`, `codex/continuation-alpha-next`, `codex/data-quality-20261013`, `codex/integration-alpha-next-20261012`, `codex/renaissance-20261024`, and `codex/parameter-ui-20261106` are ancestors of the candidate. The only-main changes were merged and CI is retained.
- `codex/batch3-opportunities` has an independent opportunity-pipeline commit not in the candidate's ancestry. Its pipeline and SEC/archetype capabilities are present in the candidate's later evolved implementation; the older version was not mechanically merged.
- `codex/next-platform-delivery` has one non-ancestor delivery commit. Its useful input bounds, versioned report contract, and diagnostic-upload behavior are superseded by the candidate's stronger MCP validation, immutable report schema 2.0, and CI artifact upload.
- `codex/project-audit-20261010` is a separate, unrelated history with 10 commits outside the candidate ancestry. Its root worktree has tracked and untracked changes and remains untouched. Its older Danelfin/Skills concepts overlap candidate capabilities; none of that dirty work is claimed as merged.


# Current state (2026-10-26)

## Cash buffer risk evidence

New experiments persist cash buffer shortfalls by session and summarize evaluated, unavailable and below-floor sessions. Risk Lab plots the configured floor against reconciled cash ratios, and Markdown/HTML reports include the summary. Earlier artifacts without this evidence display an explicit absence.

## Post-fill cash buffer — 2026-11-30

Purchase caps now use spendable cash and post-cost NAV at opening marks, including earlier fills at the same open. Unpaid dividends remain non-spendable. Close marks below the configured cash buffer produce a diagnostic.

## Strict opening evidence — 2026-11-30

Reviewable source-event, license and timing fields are now required for strict non-fixture opening fills. The sidecar survives content-addressed storage and symbol selection; missing or unsupported open observations fail closed. Tests use synthetic protocol doubles. No licensed opening data or real strategy results were qualified.

## Delayed rebalance overlap — 2026-11-30

An overlapping target now preserves its eligible open, target shares and volume basis, then submits only the difference from earlier realized paper positions. Focused and independent FIXTURE cases verify partial fills and splits with a reconciled ledger. See `BACKTEST_ASSUMPTIONS.md` for the pre-open timestamp convention and fail-closed next-open availability rule.

## Opening execution causality — 2026-11-30

Resumed from the exact draft PR #5 head `24a2360bfb33e510782bd80f89ee8bbfa7906da6` in a new isolated worktree. New replays size opening fills with the volume known at signal submission, adjusted for splits, without consulting the fill day's completed volume. The change does not certify opening execution or market capacity. The focused financial/backtest suite passed 47 tests, and independent verification passed eight split/reverse-split synthetic scenarios. Strict real/PIT acceptance remains blocked by the lack of qualified data; the full project objective remains active.

## Parameter robustness continuation — 2026-11-01

The deterministic validation layer now records a predeclared momentum lookback grid (42/63/126 sessions) without selecting or promoting a best case. Each case rebuilds a validated DAILY ReplayConfig, records metrics, fills, turnover, costs, execution status and warnings, and the experiment overfitting record counts strategy, cost, parameter, ablation, reference and walk-forward trials separately. Grid size, integer lookbacks, weekly configurations and zero-trade/flat-NAV interpretation are fail-closed. Focused tests passed 2 cases; project Ruff and Pyright passed. The latest source-specific hosted CI is recorded below; real/PIT qualification remains blocked and the full goal is ACTIVE.

The latest continuation wires that diagnostic into persisted `ExperimentRunner` results for daily `momentum` experiments and adds a Backtest Results terminal tab showing every case, execution status, costs, metrics and warnings. Other strategies, including `trend`, and weekly experiments receive an explicit `NOT_APPLICABLE` record rather than an invented sensitivity result; this keeps bounded worker trials from silently multiplying. A 140-session FIXTURE smoke completed with `COMPUTED`, `NONE` selection and lookbacks `[42, 63, 126]`; local Ruff and compile checks passed. The first hosted CI exposed a clean-wheel payment-case regression from the broader integration; after this bound, hosted CI run 42212663325 passed the full test, build, clean-wheel, dependency and secret gates. This remains fixture engineering evidence only; real/PIT/action/universe qualification is unchanged.

Independent review then reproduced a date-window leak in nested sensitivity cases. The follow-up carries the parent experiment `start/end` into every case, records each case period, creates a fresh strategy instance per replay, counts the nested cases in persisted overfitting trial components, propagates case warnings, includes `benchmark_return_basis` in comparison signatures, and routes experiment paths through junction-aware `contained_child`. A windowed FIXTURE smoke produced 60 observations from the declared start and `trials_reported=4`. Hosted CI run 42222551023 passed the full test, build, clean-wheel, dependency and secret gates; a second independent review of this final head remains pending.

## Typed benchmark integration — 2026-10-27

Full goal ACTIVE. BenchmarkSpecV1 is optional in ExperimentConfig and frozen research plans; legacy ticker configs serialize unchanged. ApplicationService persists cash/equal-weight references separately from benchmark_result, daily/weekly analytics distinguish model-assumption cash comparisons, and reports/terminal traces label typed references. Frozen cash plans/workers passed. Current source hash24a28b1f8cca6a09a0855409081fd1b719a52c5518fb28b8e5f18b68097a09c6 (65 Python files) passed447 full tests, 2 direct benchmark integration tests, 3 plan/worker integration tests, Ruff, Pyright and secret scan. Typed cash browser QA passed 12 captures with no browser errors. Second-model review was unavailable due capacity; real/PIT qualification remains blocked.

## Typed benchmark integration — 2026-10-27

Full goal ACTIVE. BenchmarkSpecV1 is now accepted as an optional ExperimentConfig reference while legacy benchmark ticker configs serialize unchanged. ApplicationService persists cash/equal-weight references separately from benchmark_result; daily and weekly analytics distinguish model-assumption cash comparisons from ordinary simulated market comparisons; reports and terminal chart labels handle typed references. Current source hash04b13c174888670389f507417b6dc7a2908bd725af5a4ed8f96ddf956d4a957c (65 Python files) passed446 full tests, 2 service integration tests, Ruff, Pyright and secret scan. Existing 7 benchmark-core tests and hand oracle remain evidence; second-model review was unavailable due capacity. Browser benchmark interaction and frozen-plan/worker benchmark wiring remain pending; real data/PIT qualification remains blocked.

## Benchmark reference continuation — 2026-10-27

Full goal ACTIVE. Main source now includes typed BenchmarkSpecV1 cash-zero-interest and explicit equal-weight references plus legacy-preserving first-eligible-open scheduling. The exact selected-asset return-basis fix is integrated as9e3d80f. Current local source hash is b617f682003bebb246ef55e1de57a4cad2534d730d453922e0493e6979af13bc across65 Python files. Full regression passed444 tests; focused benchmark tests passed7; Ruff/Pyright/secret checks passed. A separate hand-oracle process passed flat cash, exact zero-cost shares, first-open phase, fee accounting and fail-closed configuration/grid paths with unchanged source fingerprints. A second model review was attempted but unavailable due model capacity; this is explicitly unverified. Core is not yet wired into ExperimentConfig/plans/workers/analytics/UI/reports and is not published or real-data qualified. See docs/BENCHMARK_REFERENCE_ACCEPTANCE_20261027.md and evidence/benchmark-reference-20261027.

Isolated benchmark-basis component source5f86be17f76e876e460af4775b1c6d69327fbc698480f5bbf670fb4630184608 passed42 targets and independent4. Three pre-fix failures proved whole-dataset convention propagation; strategy/benchmark bases now resolve per selected basket and legacy missing metadata stays NOT_RECORDED. See docs/BENCHMARK_BASIS_ACCEPTANCE_20261026.md. This is not published/main acceptance: full regression/package/UI/current CI remain pending. Explicit BenchmarkSpec/scheduler work remains separately in progress; full objective ACTIVE.

Published8345b8e94918cdbb0410c9ea840f81c61a14fbf6 has matching remote SHA; [CI40325500811](https://github.com/SiriZhao/alpha-mosaic/actions/runs/40325500811) passed434 tests and every quality/build/base-wheel/MCP/dependency/secret gate. Seven completed financial outputs and the expected default refusal reproduced exactly from the clean commit in the same environment. Hosted installed source0f213a895bb56ece42d60e6ed165aa8e6ea531d54b07c0c3e593aeee58724dcd matches raw Git blobs;51 Windows differences are line endings only. See qualification-summary.json, hosted-ci.json and committed-reproduction.json in the RAW-weekly bundle. Later evidence-only HEAD CI is observed separately.

## Current RAW weekly continuation — 2026-10-26

Full goal ACTIVE. Final source1824b28cee25aaa1a585553b3f6c030eaab244d579c27346b35a771da102afee (62files) passed434 full tests, Ruff/Pyright/lock, source-identical wheel/sdist/clean base installation,32-tool MCP, actual eight-page/mobile browser14captures and final independent12 targets. Eight retained service cases passed11criteria: one expected default refusal, seven completions, exact repeat, raw next-open execution and separate dividend claims/cash. Explicit RAW_SPLIT_PRICE_ONLY_V1 features are derived price inputs, not observed/PIT or total-return prices. Artifact schema4 seals per-signal CSV; defaults/legacy remain unchanged. See docs/RAW_WEEKLY_ACCEPTANCE_20261026.md and immutable acceptance.json. Current publication/CI is qualified by the source-specific record above; previous397-test CI remains prior evidence. Earlier checkpoints below are historical.

## Latest interrupted-plan reconciliation checkpoint

Published qualified commit a4c5f2e53575b6a86e862aa64251de2483b86ba0 has matching remote SHA. [CI40312008132](https://github.com/SiriZhao/alpha-mosaic/actions/runs/40312008132) passed397 Linux tests and every quality/build/wheel/MCP/dependency/secret gate. Its installed LF source hash eb95dc08e3be43f543261860fe627a50737f01162511aebc23a54bb5f22d5713 matches Git source blobs; Windows0754 byte identity is separately qualified. Nine clean-commit financial outputs and three recovery classifications reproduced exactly within the same environment; no missing trial ran. Latest evidence is qualification-summary.json plus hosted-ci/committed-reproduction in the reconciliation bundle, superseding earlier pending gate snapshots without rewriting them. Subsequent evidence-only HEAD CI is observed separately. Next RAW-weekly feature work is isolated in runtime/renaissance-raw-weekly-20261026 from this commit; its design is not an accepted implementation.

Full goal ACTIVE. Windows source0754fabeee4494cff23fbf0ec5ec325972b07138ce7fbfae27c5a8419e05f1f9 passed397 full tests, zero failures/errors/skips, Ruff/Pyright/lock/secret checks, matching60-file base wheel, CLI/32-tool MCP, recovery/payment cases. Eight-page/mobile/action browser QA passed15 captures plus a focused three-capture readable view. Append-only review preserves outcomes/files and unknown process exit without retry; genuine owned-parent termination/lease release passed. Independent current-main review passed36 targets with unchanged source hash/no blockers after verified reset; initial cap/ACL failures stay separate. See RESEARCH_RECONCILIATION_ACCEPTANCE_20261026.md and current qualification-summary.json. Corecf0ebcf is preserved/integrated as1e80320; earlier checkpoints below are historical.

## Latest frozen research dispatch checkpoint

Published implementation f9dcfe33e7d9698e1f080a5d5e553567efe2f652 has matching remote SHA and [successful hosted CI40202837163](https://github.com/SiriZhao/alpha-mosaic/actions/runs/40202837163):361 Linux tests and every quality gate, including fresh wheel payment/worker cases, dependency audit and secret scan. Eight clean-commit cases/trials exactly preserve prior financial results and critics except separately validated identities. See `docs/evidence/research-dispatch-20261025/hosted-ci.json` and `committed-reproduction.json`. Draft PR #4 is updated and unmerged. Explicit reconciliation work is isolated in `runtime/renaissance-recovery-20261025`; it is not yet integrated or accepted.

Fresh base-wheel acceptance also passed:59 source files match both wheel and installed bytes; CLI doctor,31-tool MCP, frozen worker workflow and all four dividend cases/four trials complete with optional provider/UI packages absent. Local installation failures were resolved through an explicit runtime cache and bounded uv retrieval; no dependencies were relaxed. Current implementation publication/hosted CI remains its own gate.

Source `a26523a908f264868dee7eb4da6a3df92f4ab0b16a2bf65514c52d74b1b1c988` passed361 full tests with zero failures/errors/skips, including both real Windows junction fixtures; Ruff/Pyright/lock checks passed. Independent review passed14 additional dispatch cases. Six previously successful unauthorized/duplicate dispatch counterexamples now refuse experiment creation. Planned workers must match one pending frozen call/request/config/source/manifest under the global execution lease; unidentified/unsealed artifacts and original-path redirection fail closed. See `docs/RESEARCH_DISPATCH_ACCEPTANCE_20261025.md` and its own fresh-wheel/publication evidence; payment CI346 below applies to the older implementation. Explicit interrupted-plan reconciliation is still Planned, and the full goal remains ACTIVE.

## Latest ordinary-dividend payment checkpoint

Publication: implementation `c63deb9c4d4f53399c4994d3e996c0e3bf3b56f1` was pushed with matching remote SHA. [Hosted CI40201042155](https://github.com/SiriZhao/alpha-mosaic/actions/runs/40201042155) passed all gates, including346 Linux tests, payment cases in a fresh base wheel, dependency audit and secret scan. Eight clean-commit cases/trials exactly matched prior replay and analysis; critic equality excludes only the separately checked experiment ID. See the immutable `hosted-ci.json` and `committed-reproduction.json`. Draft PR #4 was updated and remains stacked on unmerged #3. This evidence-only follow-up does not change source bytes.

Machine evidence is retained in `docs/evidence/dividend-payment-20261025/acceptance.json`: final source346-test regression, matching built/installed Python bytes, a fresh base-wheel four-case/four-trial payment workflow and31-tool MCP,13 source-hash-qualified browser captures, plus original failing counterexamples. Model/missing/mixed action and feature values, empty source identities and uncertified strict signals are refused; a PIT flag alone is not observation authority. Hosted CI for the forthcoming publication remains a separate gate.

Source `0c934375a1f29c85cdd4740bafec9015916bc0a43aaf3c5178e77fb34cbdffb2` passed346 tests with RuntimeWarning treated as error, Ruff and Pyright. Ordinary USD cash dividends now accrue non-spendable ex-date claims and settle at the declared conservative post-pay-date open. Independent FIFO/cash/claim/NAV reconstruction, source-term rejection, daily/weekly/model comparison gates, immutable legacy reading, schema3 exports and readable terminal/report evidence are implemented within the explicit model. Four FIXTURE cases, four isolated plan trials, the expected blocked RAW-weekly control and13 actual browser views are retained. See docs/DIVIDEND_PAYMENT_ACCEPTANCE_20261025.md for exact evidence and limitations. Current clean-wheel/hosted publication gates must be read from their actual final records; old green CI does not certify new code.

The full objective remains ACTIVE. Strict real-data qualification, cash-in-lieu, action-aware RAW weekly adjustment, advanced portfolio/statistical/report/recovery/model work remain incomplete. No broker, paid model or validated market alpha is introduced. Earlier sections below are historical checkpoints.

## Earlier risk terminal continuation

Publication: implementation02133ef pushed and remote SHA matched; [hosted CI40159458375](https://github.com/SiriZhao/alpha-mosaic/actions/runs/40159458375) passed all quality steps, including271 Linux tests, clean wheel, dependency audit and secret scan. Clean committed realistic/stress reruns matched all replay/accounting/analysis records with Git dirty false. Draft PR #4 remains stacked on unmerged #3. The later evidence-only commit has its own CI run; no old run is silently reused.

Source `7ca17f91dbee927d7c9c788879ccfe6f1e878338954dc618b1f867393ffc9c15`:271 tests passed, Ruff/Pyright passed, clean base-wheel offline plan/FIFO/weekly/MCP passed. Risk Lab and qualified comparison now expose recorded risk, full configurations and exportable provenance. Independently reproduced missing cash-only exposure dates and legacy gaps are repaired without rewriting history. See `docs/TERMINAL_RISK_ACCEPTANCE_20261025.md`. Current hosted CI/publication must be observed for its actual commit. Dividend-payment design is reviewed but unimplemented; full platform objective remains active.

## Earlier continuation checkpoint — 2026-10-25

Publication verified: implementation `a583a1ef3721b05581e84b115f7cc127c176d3b3` is pushed with matching remote SHA. Draft PR #4 remains stacked on unmerged #3. Its hosted CI [40157996079](https://github.com/SiriZhao/alpha-mosaic/actions/runs/40157996079) passed all gates, including267 Linux tests, clean-wheel research-plan execution, dependency audit and secret scan. Clean committed reruns of four cases and six frozen trials matched the earlier replay/analysis exactly; see `docs/evidence/continuation-20261025/committed-reproduction.json`. This is a continuation checkpoint; the full objective remains active.

The overall platform goal remains active. New source hash `af12390cfe9579db641a354fee171afaa6d409c3c6bd56fa770a6f06ceca8f07` passed267 tests with RuntimeWarning treated as an error, Ruff and Pyright. Actual terminal weekly/plan actions, clean base-wheel offline workflow,31-tool MCP and eight-page browser render passed. See docs/CONTINUATION_ACCEPTANCE_20261025.md and docs/evidence/continuation-20261025/acceptance.json for exact scope.

Calendar-week rules,52-period views, independently reconciled FIFO/asset accounting and a frozen6-trial offline research workflow are implemented. Independent numeric, derived-price, parameter, import-path, junction, audit and package-provenance defects were reproduced and repaired. No historic data/report was overwritten. Strict real-data research remains blocked; adaptive model planning, advanced risk/statistical/portfolio/report/recovery requirements remain unfinished. Earlier CI records below apply to their named commits, not automatically to this new tree.

## Authoritative Renaissance checkpoint — 2026-10-24

Publication update (2026-10-25 Asia/Shanghai): implementation `a6dd38e` is pushed with matching remote SHA; draft PR #4 is stacked on #3. Hosted CI run40135345657 passed every quality gate. Clean-commit eight-case reproduction retained exact results/analytics. Later evidence-only commits have separate CI runs. Remote ChatGPT and strict real-data research remain unverified/blocked respectively.

The sections below are retained historical evidence. The current work is isolated on
`codex/renaissance-20261024`, recovered from ccd369e; the older root dirty checkout is untouched.
See ALPHA_MOSAIC_DELIVERY_REPORT.md and docs/evidence/renaissance-20261024/acceptance.json.

- 168 passed, zero failures/errors/skips, with RuntimeWarning treated as an error; four upstream calendar deprecation warnings remain visible.
- Ruff passed; Pyright0 errors; full nonignored secret-pattern scan passed. Source SHA256 `06ee532642910d385759c6ca9ceb751d6946119914777e7690dcb680faba5a8e`.
- Immutable datasets, explicit quality/quarantine, causal event/cash/position replay, gap-aware constraints and split revisions,16 fixed strategy rules, independent metrics/scientific controls, versioned experiments/reports and optional eight-page local terminal are implemented within documented limits.
- Independent reconstruction:48 seeded FIXTURE scenarios/879 fills. Eight reproducible FIXTURE cases plus a failed control; exact result/analytics equality across profiling optimization.
- Wheel/sdist built with runtime excluded. Clean base wheel imported from site-packages and completed doctor, offline experiment and real stdio MCP handshake with26 tools; OpenBB/QuantStats/Streamlit/Plotly were absent. Core needs no paid LLM.
- OSV initially found vulnerable certifi/Pillow; minimums/lock upgraded. Final139 third-party distributions plus local package collection audited with no known vulnerabilities and no skipped dependency records; exact package count is in evidence JSON.
- Browser navigation, populated charts/tables and mobile report layout verified. Screenshots are synthetic research only.
- Real capture SPY/QQQM706 rows each/UNKNOWN adjustment, TLT EMPTY: no dataset/return published. Strict real historical acceptance remains BLOCKED by PIT/action/membership/delisting evidence.
- Full AI planner, weekly research, closed-lot statistics and advanced optimization/selection correction remain Partial/Planned. Hosted CI and remote ChatGPT are separate verification gates; release status is recorded in the delivery addendum.

## Batch 5 delivered

- Added `FrameworkIntegrationMatrix` and `alphamosaic frameworks` for the seven requested upstream resources. Adapter, install, startup, computation and validation states are independent fields.
- Added `BacktestEngineAdapter`, `PaperReplayAdapter`, and an explicit QuantStats analytics adapter. QuantStats is not represented as a second execution engine.
- Added deterministic same-input comparison with dataset fingerprint, session/fill/cash/NAV checks, fees, slippage and difference explanations.
- Replaced the empty forward-paper extension with immutable source-hashed signal freezing and idempotent T+5/T+20/T+60 paper outcomes using frozen cost assumptions.
- Added `StrategyEvaluationRegistry` evidence recording for strategy version, engine, source fingerprint, metrics and failure evidence; it cannot promote a strategy.
- Added 3 framework/engine/forward contract tests. Full suite now passes 34 tests.

## Measured evidence

- Python 3.12.14 environment: Ruff passed; Pyright passed with the parent repository virtualenv; Pytest 34 passed.
- Live OpenBB/Nasdaq AAPL request: 277 rows, about 9.91 seconds.
- Live explicit scan: AAPL/MSFT/NVDA, run `683d84524a5b400d895aa67c2c7d7804`, 3 eligible and 3 candidates, `REAL_DATA`; MCP ranking returned the same run ID.
- QuantStats 0.0.86 installed and used; LEAN/Docker absent. VectorBT, FinRL-X, FinRL, AI Hedge Fund and Backtrader intentionally not installed.

## Acceptance boundary

All replay/forward tests use fixtures or reconstructed data and are engineering evidence only. OpenBB current-history diagnostics are not PIT-certified because adjustment, delisting, historical-universe and corporate-action coverage is incomplete. No demonstrated alpha, advisory eligibility, broker execution or real-account return is claimed.

`uv`, `pip-audit` and GitHub push are unavailable in this continuation: `uv`/audit tooling is absent and the GitHub CLI token returns HTTP 401. The exact checks remain in [BATCH5_FRAMEWORK_AND_ALPHA_VALIDATION.md](BATCH5_FRAMEWORK_AND_ALPHA_VALIDATION.md).

## Integration continuation (2026-10-12)

The release branch `codex/integration-alpha-next-20261012` was created from
`origin/main` and reconciles Batch 5, platform delivery, opportunity QA, and adapter
work without modifying the occupied legacy integration worktree. Current measured
baseline is 43 passing tests, Ruff pass, Pyright pass with zero diagnostics, locked uv
sync pass, wheel/sdist build pass, clean-wheel doctor pass, secret scan pass, MCP smoke
pass, and forward-store initialization pass. The bounded six-symbol live sample found
6/6 validated bars and produced a persisted FAST report; optional deep providers were
not configured. See [INTEGRATION_ACCEPTANCE_20261011.md](INTEGRATION_ACCEPTANCE_20261011.md).

## Continuation acceptance (2026-10-12)

- Baseline: PR #1 head `de2fe0c`; dirty concurrent worktree preserved in a separate branch.
- Forward P0 fixed with append-only `observations`, immutable `mature_outcomes`, legacy migration compatibility, persisted bar idempotency, late-data handling, cutoff checks, exchange-session validation and frozen-result conflict protection.
- Factor aliases now define `volume_ratio`, `volatility_20d` and date-aligned `market_regime`; archetype prerequisites abstain when evidence is missing.
- Deep opportunity ranking only changes when a validated Danelfin observation or same-period SEC result is present. Model-only or unavailable services leave baseline ordering and emit NO_ACTION.
- SEC facts are constrained to annual forms, fiscal end, fiscal year, duration and filing cutoff; revisions after cutoff and mixed periods are excluded.
- Full local regression: 50 passed; Ruff passed; Pyright passed with zero diagnostics. Warnings are dependency deprecations and an existing MCP transport cleanup warning.
- Real providers were not re-called in this continuation because the bounded evidence run already exists and optional research credentials are not configured. No alpha or advisory eligibility is claimed.

## Data chain repair (2026-10-13)

See docs/audits/DATA_QUALITY_ACCEPTANCE_20261013.md for the latest continuation evidence.
Null-volume SPY prices now participate in price-only validation; QQQM is independent.
Reports expose separate benchmark, factor, research, action and software states.
The real bounded run 2955da45109a443e9ac16ba8a2d5c6eb produced 30/29/10 with all
relative SPY/QQQM factors present. The frozen-source six-symbol run
1a7d0349fbd646a7ba5b3b5dae3c1201 produced both-benchmark historical diagnostics.
72 tests, Ruff, Pyright, build, clean-wheel doctor and real stdio MCP passed.
Overall research remains PARTIAL / PRELIMINARY_RESEARCH_ONLY / NO_ACTION because
basic financial evidence, exchange mapping and investment-grade PIT coverage are incomplete.

CI evidence for this data-quality branch: PR #3 checks passed in Actions runs
38417014880 and 38416829439. Dependency-audit export now includes optional extras
and omits the unpublished project itself. Software checks do not turn reconstructed
market data into PIT certification or establish alpha.

Expanded security audit found diskcache through an unused openbb-sec dependency.
Removed that unused optional dependency (the direct official SEC JSON adapter remains)
and regenerated the locked graph from 152 to 111 packages with retained versions.
Earlier base-only CI success is not sufficient; final all-extras CI is the gate.

2026-10-14 follow-up: post-security network run 427f3524a46d43a78920383abc2a52a0
returned provider OK but stale price histories. Both benchmarks were BLOCKED;
zero candidates / NO_ACTION. The 10-13 success remains historical evidence only.
After dependency pruning, 72 tests and all local software/build/MCP checks passed.
