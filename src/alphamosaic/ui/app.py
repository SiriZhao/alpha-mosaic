"""Local Streamlit research terminal backed by the authoritative application service."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from alphamosaic import __file__ as package_file
from alphamosaic import __version__
from alphamosaic.core.service import ApplicationService
from alphamosaic.reporting.research import benchmark_display_points, dividend_accounting_evidence
from alphamosaic.ui import agent_workspace, archive
from alphamosaic.ui.study import STUDY_PAGE, market_study
from alphamosaic.ui.views import comparison_views, evidence_caption, qualify_figure, risk_views

st.set_page_config(page_title="AlphaMosaic Research", page_icon="◈", layout="wide")
st.markdown("""<style>
.stApp{background:#0b111b}div[data-testid="stMetric"]{background:#131f30;border:1px solid #26394e;border-radius:9px;padding:16px}
h1,h2,h3{letter-spacing:-.025em}div[data-testid="stSidebar"]{background:#101b2b}
</style>""", unsafe_allow_html=True)


@st.cache_resource
def resources() -> tuple[ApplicationService, ThreadPoolExecutor]:
    return ApplicationService(), ThreadPoolExecutor(max_workers=1, thread_name_prefix="research-ui")


service, executor = resources()
st.sidebar.markdown("# ◈ AlphaMosaic\nAGENT RESEARCH · 本机终端")
page = st.sidebar.radio("Workspace", ["Research Overview", STUDY_PAGE, agent_workspace.PAGE, archive.PAGE, "Data Explorer", "Strategy Lab", "Backtest Results", "Experiment Comparison", "Risk Lab", "AI Research", "Reports"], key="workspace")
st.sidebar.caption(f"本机终端 {__version__}　·　USD　·　仅研究")
st.sidebar.caption(f"行情源　{service.settings.market.source}")
with st.sidebar.expander("版本与工作区"):
    st.text(f"代码\n{Path(package_file).parent}\n数据\n{service.home}")
    st.caption("仅运行本机研究。静态 HTML 不启动服务。Codex 需在已连接的研究项目中打开。")
    st.caption("历史成分档案只读。未冻结前向记录。")
st.title(page)
st.caption("本地研究　·　可核验的输入、回放与报告")
st.info("历史研究不代表实时行情。FIXTURE 仅验证软件，尚无经独立验证的超额收益。")


def plot_result(item: dict[str, Any], risk: bool = False) -> None:
    result, config = item["result"], item["config"]
    st.caption(evidence_caption(item))
    fig = go.Figure()
    traces = [(config["strategy"], result["equity"])]
    benchmark_points = benchmark_display_points(item)
    if benchmark_points is not None and item["analysis"]["benchmark_status"].startswith("COMPARABLE"):
        traces.append(benchmark_points)
    else:
        st.warning("Benchmark comparison blocked: " + item["analysis"]["benchmark_status"])
    for label, points in traces:
        values = [p["nav"] / config["replay"]["initial_cash"] for p in points]
        if risk:
            peak = 1.0
            underwater = []
            for value in values:
                peak = max(peak, value)
                underwater.append(value / peak - 1)
            values = underwater
        fig.add_trace(go.Scatter(x=[p["session"] for p in points], y=values, name=label))
    fig.update_layout(template="plotly_dark", height=440, margin=dict(l=20, r=20, t=35, b=20), yaxis_title="Drawdown" if risk else "NAV / initial cash", title="Costs: " + str({k: config["replay"].get(k) for k in ("fee_bps", "slippage_bps", "spread_bps")}))
    qualify_figure(fig, [item])
    st.plotly_chart(fig, width="stretch")


def select_result() -> dict[str, Any] | None:
    rows = [r for r in service.research_experiments() if r["status"] == "COMPLETED"]
    if not rows:
        st.warning("No completed experiments. Create a dataset, then run Strategy Lab.")
        return None
    selected = st.selectbox("Experiment", [r["experiment_id"] for r in rows])
    return service.research_result(str(selected))


def open_study() -> None:
    st.session_state.workspace = STUDY_PAGE


def open_archive() -> None:
    st.session_state.workspace = archive.PAGE


def open_agents() -> None:
    st.session_state.workspace = agent_workspace.PAGE


if page == agent_workspace.PAGE:
    agent_workspace.screen(service)
elif page == archive.PAGE:
    archive.screen(service, executor)
elif page == STUDY_PAGE:
    market_study(service, executor)
elif page == "Research Overview":
    st.subheader("市场研究 · Market Study")
    st.caption("输入股票池，查看候选排序、组合风险、历史回测与样本外结果，或读取本地研究报告。")
    st.button("打开市场研究", on_click=open_study, type="primary")
    st.subheader("Agent 工作台")
    st.caption("核验一份报告，交给六个 Skills 里的对应技能，或将价格快照登记到实验室。")
    st.button("打开 Agent 工作台", on_click=open_agents)
    st.subheader("历史成分与标普总回报")
    st.caption("2015 – 2025　·　历史成分、SEC 年报、SPY 与 SPTR。查看成本压力和剔除最大贡献股后的结果。")
    st.button("打开历史成分研究", on_click=open_archive)
    recent = service.archive_runs()
    if recent:
        st.caption(f"最近历史任务　{recent[0]['status']}　·　{recent[0]['step']}　·　{recent[0]['run_id']}")
    st.divider()
    st.subheader("实验工作区")
    datasets, experiments = service.research_datasets(), service.research_experiments()
    cols = st.columns(4)
    for col, label, value in zip(cols, ["Datasets", "Experiments", "Strategies", "Failed / interrupted"], [len(datasets), len(experiments), len(service.research_strategies()), sum(e["status"] != "COMPLETED" for e in experiments)], strict=True):
        col.metric(label, value)
    st.subheader("Latest experiments")
    st.dataframe(experiments, width="stretch")
    st.subheader("Research queue")
    st.write("Review data provenance and cost assumptions. Freeze a hypothesis before holdout evaluation. Acquire licensed corporate-action and delisting coverage before interpreting real historical performance.")
    if st.button("Create deterministic synthetic dataset", type="primary"):
        with st.spinner("Generating 504 exchange sessions; no market API calls"):
            manifest = service.research_demo()
        st.success("FIXTURE dataset registered: " + manifest["dataset_id"])
elif page == "Data Explorer":
    datasets = [d for d in service.research_datasets() if d.get("state") == "AVAILABLE"]
    if not datasets:
        st.warning("No local datasets. Create the offline demo in Research Overview.")
    else:
        dataset_id = st.selectbox("Versioned dataset", [d["dataset_id"] for d in datasets])
        store = service.experiment_runner().datasets
        manifest = store.manifest(dataset_id)
        st.json(manifest, expanded=False)
        data = store.load(dataset_id)
        symbol = str(st.selectbox("Instrument", list(data.bars)))
        rows = [b.model_dump(mode="json") for b in data.bars[symbol]]
        st.caption("Provider: " + rows[0]["source"] + " · " + rows[0]["data_quality"] + " · adjustment: " + rows[0]["adjustment_policy"] + " · timezone: UTC · availability follows known_at")
        frequency = st.radio("Price view", ["Daily", "Complete calendar weeks"], horizontal=True)
        if frequency == "Complete calendar weeks":
            from alphamosaic.data.weekly import aggregate_weekly
            try:
                weekly_data = aggregate_weekly(data)
                rows = [b.model_dump(mode="json") for b in weekly_data.bars[symbol]]
                st.caption("XNYS complete natural weeks; available_at is the latest component availability. Incomplete boundary weeks are excluded.")
                st.json([w.model_dump(mode="json") for w in weekly_data.excluded_weeks[symbol]], expanded=False)
            except ValueError as exc:
                st.warning(str(exc))
                rows = []
        if rows:
            st.line_chart(pd.DataFrame(rows).set_index("last_session" if frequency == "Complete calendar weeks" else "session")[["close"]])
        st.dataframe(rows, width="stretch")
elif page == "Strategy Lab":
    datasets = [d for d in service.research_datasets() if d.get("state") == "AVAILABLE"]
    st.dataframe(service.research_strategies(), width="stretch", hide_index=True)
    if not datasets:
        st.warning("Create a dataset in Research Overview first.")
    else:
        dataset_id = st.selectbox("Dataset", [d["dataset_id"] for d in datasets])
        data = service.experiment_runner().datasets.load(dataset_id)
        strategy = str(st.selectbox("Strategy", [r["name"] for r in service.research_strategies()]))
        with st.form("experiment"):
            symbols = st.multiselect("Assets", list(data.bars), default=[next(iter(data.bars))])
            benchmark_mode = st.selectbox("Benchmark reference", ["Legacy ticker", "Zero-interest cash model", "Equal-weight basket"])
            benchmark = st.selectbox("Benchmark ticker", list(data.bars)) if benchmark_mode == "Legacy ticker" else "SPY"
            period = next(iter(data.bars.values()))
            start = st.date_input("Evaluation start (earlier data is warmup)", value=period[min(80, len(period) - 2)].session, min_value=period[0].session, max_value=period[-2].session)
            end = st.date_input("Evaluation end", value=period[-1].session, min_value=period[1].session, max_value=period[-1].session)
            weekly_strategy = strategy.startswith("weekly_")
            lookback = 63
            weekly_parameters = {"lookback_weeks": 12, "trend_short_weeks": 4, "trend_long_weeks": 12}
            weekly_feature_policy = "LEGACY_REJECT_RAW_ACTIONS"
            if weekly_strategy:
                st.caption("Signals use completed natural weeks; execution remains at a later daily open.")
                weekly_feature_policy = st.selectbox("Weekly signal price policy", ["LEGACY_REJECT_RAW_ACTIONS", "RAW_SPLIT_PRICE_ONLY_V1"])
                st.caption("RAW_SPLIT_PRICE_ONLY_V1 derives split-only price features. Dividends are excluded from the signal; separate portfolio accounting retains earned income. Derived values are not observed quotes or certified PIT data. The default refuses RAW corporate-action weekly research.")
                if strategy == "weekly_momentum":
                    weekly_parameters["lookback_weeks"] = int(st.number_input("Lookback weeks", 2, 104, 12))
                if strategy == "weekly_trend":
                    weekly_parameters["trend_short_weeks"] = int(st.number_input("Short trend weeks", 2, 103, 4))
                    weekly_parameters["trend_long_weeks"] = int(st.number_input("Long trend weeks", 3, 104, 12))
            else:
                lookback = st.number_input("Lookback sessions", 20, 252, 63)
            costs = st.selectbox("Cost scenario", ["realistic", "stress", "zero"])
            question = st.text_input("Research hypothesis", "Does this unchanged baseline survive explicit transaction costs?")
            submit = st.form_submit_button("Run local experiment", type="primary")
        if submit:
            if "job" in st.session_state and not st.session_state.job.done():
                st.warning("One experiment is already running.")
            else:
                from alphamosaic.backtesting.models import ReplayConfig, preset_config
                replay_config = preset_config(costs).model_dump(mode="json")
                replay_config.update(lookback=int(lookback), decision_frequency="WEEKLY" if weekly_strategy else "DAILY", weekly_parameters=weekly_parameters, weekly_feature_policy=weekly_feature_policy)
                config = {"dataset_id": dataset_id, "strategy": strategy, "symbols": symbols, "benchmark": benchmark, "start": str(start), "end": str(end), "question": question, "replay": replay_config}
                if benchmark_mode != "Legacy ticker":
                    from alphamosaic.backtesting.benchmarks import cash_zero_interest, equal_weight
                    benchmark_symbols = symbols if benchmark_mode == "Equal-weight basket" else [symbols[0]] if symbols else []
                    if not benchmark_symbols:
                        st.error("Select at least one asset before creating a typed benchmark reference.")
                        st.stop()
                    benchmark_sessions = tuple(bar.session for bar in data.bars[benchmark_symbols[0]]
                        if start <= bar.session <= end)
                    benchmark_replay = ReplayConfig.model_validate(replay_config)
                    if benchmark_mode == "Equal-weight basket" and weekly_strategy:
                        benchmark_replay = benchmark_replay.model_copy(update={
                            "decision_frequency": "DAILY",
                            "weekly_feature_policy": "LEGACY_REJECT_RAW_ACTIONS",
                        })
                    if benchmark_mode == "Zero-interest cash model":
                        spec = cash_zero_interest(benchmark_sessions, initial_cash=replay_config["initial_cash"],
                            replay_config=benchmark_replay)
                    else:
                        spec = equal_weight(tuple(benchmark_symbols), benchmark_sessions,
                            initial_cash=replay_config["initial_cash"], replay_config=benchmark_replay)
                    config["benchmark_spec"] = spec.model_dump(mode="json")
                st.session_state.job = executor.submit(service.research_experiment, config)
        if "job" in st.session_state:
            if st.session_state.job.done():
                try:
                    item = st.session_state.job.result()
                    st.success(f"{item['status']} · {item['experiment_id']}") if item["status"] == "COMPLETED" else st.error(item.get("error"))
                except Exception as exc:
                    st.error(str(exc))
            else:
                st.status("Experiment running in background; use Refresh for current status.")
                st.button("Refresh")
elif page == "Experiment Comparison":
    rows = service.research_experiments()
    ids = st.multiselect("Compare up to 10 experiments", [r["experiment_id"] for r in rows], max_selections=10)
    if ids:
        try:
            comparison = service.research_comparison(ids)
            comparison_views([service.research_result(key) for key in ids], comparison)
        except (ValueError, OSError, KeyError) as exc:
            st.error("Comparison evidence could not be loaded: " + str(exc))
elif page == "AI Research":
    st.caption("Frozen offline research workflow · deterministic planner and independent critic · optional text adapter · broker disabled")
    datasets = [d for d in service.research_datasets() if d.get("state") == "AVAILABLE"]
    if datasets:
        dataset_id = st.selectbox("Plan dataset", [d["dataset_id"] for d in datasets], key="plan_selection")
        plan_manifest = service.experiment_runner().datasets.manifest(dataset_id)
        instruments = plan_manifest["instruments"]
        transfer = st.session_state.get("plan_transfer", {})
        defaults, reference = agent_workspace.plan_defaults(plan_manifest, transfer)
        if not defaults:
            st.info("该数据集仅含股票和 SPY 的日线。请按原报告选择股票池，或从 Agent 工作台重新登记同一报告。")
        with st.form("research_plan"):
            symbols = st.multiselect("Plan assets", instruments, default=defaults, key=f"assets-{dataset_id}")
            benchmark = st.selectbox("Plan benchmark", instruments, index=reference, key=f"benchmark-{dataset_id}")
            strategies = st.multiselect("Predeclared strategies (up to 3)", [r["name"] for r in service.research_strategies()], default=["buy_and_hold", "trend"], max_selections=3)
            question = st.text_input("Frozen hypothesis", "Do unchanged baseline rules survive realistic and stress costs on this fixed dataset?")
            freeze = st.form_submit_button("Freeze research plan")
        if freeze:
            try:
                plan = service.plan_research({"dataset_id": dataset_id, "question": question, "symbols": symbols, "benchmark": benchmark, "strategies": strategies})
                st.success("Plan frozen: " + plan["plan_id"])
            except ValueError as exc:
                st.error(str(exc))
    try:
        plans = service.research_plans()
    except ValueError as exc:
        st.error(str(exc))
        plans = []
    if plans:
        plan_id = str(st.selectbox("Frozen plan", [p["plan_id"] for p in plans]))
        state = service.research_plan(plan_id)
        st.write("Status: " + state["status"])
        st.json(state["plan"], expanded=False)
        plan_busy = "plan_job" in st.session_state and not st.session_state.plan_job.done()
        if state["status"] == "FROZEN" and st.button("Execute frozen local plan", type="primary", disabled=plan_busy):
            st.session_state.plan_job = executor.submit(service.run_research_plan, plan_id)
            st.session_state.plan_job_plan_id = plan_id
            st.session_state.plan_job_label = "Executing frozen research trials"
        if state["status"] in {"INCOMPLETE_OR_RUNNING", "RECONCILIATION_IN_PROGRESS", "INTERRUPTED"}:
            st.caption("Saved state does not prove a process is running. Reconciliation inspects existing work and closes interrupted attempts without rerunning trials; active execution blocks it.")
            label = "Inspect late response evidence" if state["status"] == "INTERRUPTED" else "Reconcile saved attempts (no rerun)"
            if st.button(label, disabled=plan_busy):
                st.session_state.plan_job = executor.submit(service.reconcile_research_plan, plan_id)
                st.session_state.plan_job_plan_id = plan_id
                st.session_state.plan_job_label = "Reconciling saved evidence; no trials run"
        if "plan_job" in st.session_state:
            st.caption("Job plan: " + st.session_state.get("plan_job_plan_id", "previous selection"))
            if st.session_state.plan_job.done():
                try:
                    st.write(st.session_state.plan_job.result()["status"])
                except Exception as exc:
                    st.error(str(exc))
            else:
                st.status(st.session_state.get("plan_job_label", "Research job pending"))
                st.button("Refresh plan")
        try:
            report = service.research_plan_report(plan_id)
        except (ValueError, OSError) as exc:
            st.error("Computed plan report unavailable; saved audit remains available: " + str(exc))
            report = None
        if report is not None and report.get("reconciliation"):
            st.subheader("Interrupted-run evidence")
            st.caption("Recovered artifacts remain separate from original tool outcomes. A saved complete artifact does not prove the original process exited successfully.")
            summary = next((event["payload"] for event in report["reconciliation"] if event["kind"] == "RECONCILIATION_FINISHED"), None)
            if summary is not None:
                for column, title, value in zip(st.columns(4),
                    ["Recorded outcomes", "Recovered artifacts", "Unresolved attempts", "Trials not started"],
                    [summary["recorded_outcomes"], summary["recovered_completed_artifacts"], summary["unresolved_attempts"], len(summary["unattempted_ordinals"])], strict=True):
                    column.metric(title, value)
            records = [event["payload"] for event in report["reconciliation"] if event["kind"] == "RECOVERED_ATTEMPT"]
            if records:
                st.dataframe([{"Trial": record["ordinal"] + 1,
                    "Evidence": {"RECORDED_OUTCOME_PRESERVED": "Original outcome retained", "RECOVERED_COMPLETED_ARTIFACT": "Matched complete artifact", "INTERRUPTED_UNRESOLVED": "Unresolved attempt"}[record["classification"]],
                    "Original outcome": (record.get("recorded_outcome") or {}).get("status", "Not recorded"),
                    "Artifact": (record.get("artifact") or {}).get("experiment_id"),
                    "Process exit": "Not observed" if record["exit_status"] == "NOT_OBSERVED" else "Not reevaluated",
                    "Uncertainty": record.get("unresolved_reason", {}).get("reason")} for record in records], width="stretch")
        if report is not None:
            st.json(report, expanded=False)
        with st.expander("Audit events", expanded=False):
            st.dataframe(state["events"], width="stretch")
        st.download_button("Download plan evidence" if report is not None else "Download saved audit", data=json.dumps(report if report is not None else state, indent=2), file_name="research-plan.json", mime="application/json")
    else:
        st.info("Freeze a plan to inspect its hypothesis, fixed trials, dataset review and quota before execution.")
else:
    item = select_result()
    if item:
        if page in {"Backtest Results", "Risk Lab"}:
            plot_result(item, page == "Risk Lab")
            if page == "Backtest Results":
                st.json(item["analysis"], expanded=False)
            if page == "Backtest Results":
                tabs = st.tabs(["Fills", "Orders", "Positions", "Cash ledger", "Warnings", "Closed FIFO matches", "Asset accounting", "Weekly view", "Parameter robustness", "Dividend accounting", "Signal price features"])
                for tab, key in zip(tabs[:5], ["fills", "orders", "equity", "cash_ledger", "diagnostics"], strict=True):
                    tab.dataframe(item["result"].get(key, []), width="stretch")
                trades = item["analysis"].get("trade_analysis", {})
                tabs[5].caption("Each closed row is a FIFO sell-to-entry matching segment; open lots do not count as wins or losses.")
                tabs[5].dataframe(trades.get("closed_lots", []), width="stretch")
                tabs[5].json(trades.get("conventions", {}), expanded=False)
                tabs[6].dataframe(trades.get("asset_attribution", []), width="stretch")
                tabs[6].json(trades.get("reconciliation", {"status": "NOT_EVALUATED_LEGACY_RESULT"}))
                weekly = item["analysis"].get("weekly", {})
                tabs[7].caption("52 completed-week periods/year; boundary intervals and daily risk remain separate.")
                tabs[7].json(weekly, expanded=False)
                with tabs[8]:
                    sensitivity = item["analysis"].get("parameter_sensitivity", {})
                    st.subheader("Predeclared parameter sensitivity")
                    st.caption("Each listed case was run independently. No lookback is selected or promoted; fixture and historical sensitivity do not establish prospective stability or alpha.")
                    st.write({key: sensitivity.get(key) for key in ("status", "strategy", "selection", "trial_count", "computed_cases", "failed_cases") if key in sensitivity})
                    cases = sensitivity.get("cases", [])
                    if cases:
                        rows = [{"Lookback sessions": case.get("lookback"),
                                 "Status": case.get("status"),
                                 "Execution": case.get("execution_status", "NOT_RECORDED"),
                                 "Observations": case.get("observations"),
                                 "Fills": case.get("fills"),
                                 "Turnover": case.get("turnover"),
                                 "Fees USD": case.get("fees_usd"),
                                 "Slippage USD": case.get("slippage_cost_usd"),
                                 "Return": (case.get("metrics") or {}).get("return"),
                                 "Sharpe": (case.get("metrics") or {}).get("sharpe"),
                                 "Warnings": "; ".join(case.get("warnings", [])) or ""}
                                for case in cases]
                        st.dataframe(rows, width="stretch", hide_index=True)
                    else:
                        st.info(sensitivity.get("reason", "No parameter sensitivity evidence was recorded."))
                    if sensitivity.get("limitations"):
                        st.caption("Limitations: " + " · ".join(sensitivity["limitations"]))
                dividend_evidence = dividend_accounting_evidence(item)
                with tabs[9]:
                    st.subheader("Dividend rights and cash availability")
                    st.caption(dividend_evidence["convention"])
                    if dividend_evidence["dividend_accounting"] == "PAY_DATE_RECEIVABLE":
                        reconciliation = trades.get("reconciliation", {})
                        outstanding = reconciliation.get("outstanding_dividend_receivables_usd")
                        cash_col, claim_col = st.columns(2)
                        cash_col.metric("Cash at final valuation", f"${item['result']['equity'][-1]['cash']:,.2f}")
                        claim_col.metric("Unpaid dividend claims", "Not reconciled" if outstanding is None else f"${outstanding:,.2f}")
                        st.caption("Earned dividend rights are separate from spendable cash. Sold shares retain their frozen entitlement.")
                        entitlements = dividend_evidence.get("entitlements")
                        payments = dividend_evidence.get("payments")
                        if entitlements is None:
                            st.warning("Entitlement records were not recorded.")
                        elif entitlements:
                            st.dataframe(entitlements, width="stretch", hide_index=True)
                        else:
                            st.info("No dividend entitlement events in this evaluated period.")
                        if payments is None:
                            st.warning("Payment records were not recorded.")
                        elif payments:
                            st.dataframe(payments, width="stretch", hide_index=True)
                        else:
                            st.info("No dividend cash payments in this evaluated period; inspect outstanding claims separately.")
                    st.json(dividend_evidence, expanded=False)
                with tabs[10]:
                    from alphamosaic.reporting.research import weekly_feature_evidence
                    feature_evidence = weekly_feature_evidence(item)
                    st.subheader("Derived weekly signal prices")
                    st.caption(feature_evidence["convention"])
                    st.json(feature_evidence, expanded=False)
                    feature_rows = [{"Signal": signal["signal_id"], "Instrument": feature["symbol"],
                        "Week ending": feature["last_session"], "Share-unit anchor": feature["unit_anchor"],
                        "Price (USD/anchor share)": feature["close"],
                        "Applied splits (new/old shares)": "; ".join(f"{split['effective_date']}: {split['ratio']:g}"
                            for split in feature["applied_splits"]) or "None",
                        "Decision (UTC)": feature["decision_at"], "Evidence": feature["evidence_kind"],
                        "Price basis": feature["return_basis"], "Parent quality": feature["parent_data_quality"],
                        "Dependency fingerprint": feature["dependency_fingerprint"],
                        "Input fingerprints": json.dumps(feature["input_row_fingerprints"])}
                        for signal in item["result"].get("signals", []) for feature in signal.get("feature_evidence", [])]
                    if feature_rows:
                        st.dataframe(feature_rows, width="stretch", hide_index=True)
                    else:
                        st.info("No derived price features were recorded for this experiment; the requested policy alone does not prove consumption.")
            else:
                risk_views(item)
                st.warning("Cost stress is a separate experiment. Factor causality, capacity certification and executable opening liquidity remain unverified.")
        elif page == "Reports":
            path = service.experiment_runner().store.path(item["experiment_id"])
            for name, mime in (("report.html", "text/html"), ("report.md", "text/markdown"), ("experiment.json", "application/json")):
                st.download_button("Download " + name, (path / name).read_bytes(), file_name=name, mime=mime)
            if item.get("artifact_schema_version", 1) >= 4:
                st.download_button("Download weekly_price_features.csv", (path / "weekly_price_features.csv").read_bytes(), file_name="weekly_price_features.csv", mime="text/csv")
            st.markdown((path / "report.md").read_text(encoding="utf-8"))
