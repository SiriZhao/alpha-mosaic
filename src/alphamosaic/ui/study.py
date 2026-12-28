"""User-triggered market studies and checksum-verified local study reports."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import streamlit as st

from alphamosaic.backtesting.selection import SELECTORS
from alphamosaic.core.progress import InterruptedStudy, StudyProgress
from alphamosaic.core.service import ApplicationService
from alphamosaic.screening.universe import normalize_symbols

STUDY_PAGE = "Market Study · 市场研究"


def _pct(value: float | None) -> str:
    return "—" if value is None else f"{value:.2%}"


def _show_report(report: dict[str, Any]) -> None:
    st.subheader("研究报告")
    st.code(report["run_id"], language=None)
    st.caption(f"截止 {report['cutoff']} · {report['acceptance']} · {report['source']}")
    if report["acceptance"] == "FIXTURE":
        st.warning("FIXTURE · 合成数据仅用于验证软件行为。")
    if report["scan_status"] != "OK" or report["status"] != "COMPLETED":
        st.warning(
            f"研究 {report['status']} · 扫描 {report['scan_status']}。请核对缺失因子、排除原因和基准。"
        )
    ranking, risk, evaluation, evidence = st.tabs(
        ["候选与个股", "组合风险", "历史与样本外", "证据与下载"]
    )
    with ranking:
        st.caption("研究分为启发式相对排名，缺失输入会降低覆盖率。分数不代表收益概率。")
        rows = [
            {
                "股票": item["ticker"],
                "研究排名": item["research_rank"],
                "研究分": item["research_score"],
                "覆盖率": _pct(item["factor_coverage"]),
                "63 日动量": _pct(item["factors"].get("momentum_63d")),
                "63 日波动率": _pct(item["factors"].get("volatility_63d")),
                "来源": item["source"],
                "证据": item["data_quality"],
            }
            for item in report["ranking"]
        ]
        if rows:
            st.dataframe(rows, hide_index=True, width="stretch")
        else:
            st.info("没有通过筛选的标的。")
        for item in report["research"]:
            signal = item["fused_signal"]
            with st.expander(f"{item['symbol']} · {signal['direction']}"):
                for line in signal["rationale"]:
                    st.text(line)
                for line in signal["conflicts"] + item["downside_risks"]:
                    st.warning(line)
                st.json(item, expanded=False)
        if report["exclusions"]:
            st.write("排除原因")
            st.json(report["exclusions"])
    with risk:
        portfolio = report.get("portfolio", {})
        if portfolio.get("status") == "COMPUTED":
            st.caption(
                f"等权持仓 · {portfolio['start']} 至 {portfolio['end']} · {portfolio['adjustment_policy']} · 历史压力窗口不含交易费用"
            )
            columns = st.columns(3)
            columns[0].metric("年化波动率", _pct(portfolio["annualized_volatility"]))
            columns[1].metric("持有期最大回撤", _pct(portfolio["buy_and_hold_max_drawdown"]))
            columns[2].metric("最差 5 日窗口", _pct(portfolio["worst_5_session_window"]["return"]))
            st.dataframe(
                [
                    {
                        "股票": symbol,
                        "权重": _pct(weight),
                        "个股年化波动率": _pct(portfolio["asset_volatility"][symbol]),
                        "方差贡献": _pct(portfolio["variance_contribution"][symbol]),
                    }
                    for symbol, weight in portfolio["weights"].items()
                ],
                hide_index=True,
                width="stretch",
            )
            st.write("日收益相关系数")
            st.dataframe(portfolio["correlation"], width="stretch")
        else:
            st.warning("组合风险不可用，未对剩余标的重新配权。")
            st.json(portfolio)
    with evaluation:
        params, strategy = report["parameters"], report["strategy"]
        st.caption(
            f"{params['strategy']} · 手续费 {params['fee_bps']} bp · 滑点 {params['slippage_bps']} bp · 使用排序前股票池"
        )
        if selection := report.get("selection"):
            st.write("截止日选股")
            st.caption("历史窗口按各自的日期重新排名。缺少合格年报的股票不会进入财报选股组合。")
            st.dataframe([{
                "股票": row["symbol"], "目标权重": _pct(selection["weights"].get(row["symbol"], 0.0)),
                "排名分": row["score"], "较早价格动量": _pct(row["momentum_125_skip_21"]),
                "申报编号": row.get("accession", "—"),
            } for row in selection["ranked"]], hide_index=True, width="stretch")
            if buffer := selection.get("buffer"):
                kept = "、".join(buffer["retained"]) or "无"
                st.caption(f"换股缓冲保留上期目标中的 {kept}。本次保留范围至第 {buffer['rank_limit']} 名。")
            if selection["excluded"]:
                st.json(selection["excluded"])
            forward = report["selection_forward"]
            st.write(f"前向观察 · {forward['status']}")
            if forward.get("entry_session"):
                st.caption(f"首次开盘 {forward['entry_session']}，第 63 次收盘 {forward['end_session']}。")
        result = strategy.get("result", {})
        if result:
            st.write(f"历史纸面回放 · {strategy['acceptance']} · {result['observations']} 个交易日")
            cols = st.columns(3)
            cols[0].metric("扣费后累计收益", _pct(result["net_return_after_costs"]))
            cols[1].metric("最大回撤", _pct(result["metrics"]["max_drawdown"]))
            cols[2].metric("纸面成交笔数", result["fill_count"])
            if not result["fill_count"]:
                st.warning("本次没有模拟成交，现金净值不能证明策略有效。")
            if result["benchmarks"]:
                st.dataframe(
                    [
                        {
                            "同期基准": symbol,
                            "基准收益": _pct(values["return"]),
                            "策略超额": _pct(values["excess_return"]),
                            "口径": result["benchmark_status"][symbol],
                        }
                        for symbol, values in result["benchmarks"].items()
                    ],
                    hide_index=True,
                    width="stretch",
                )
            wf = result.get("walk_forward", {})
            if wf.get("status") == "COMPUTED":
                st.caption("固定参数滚动检验。每折重置现金，合并收益不代表连续实盘表现。")
                control = wf.get("same_universe_control", {})
                if control.get("status") == "COMPUTED":
                    st.write(
                        f"同池等权买入持有净收益 {_pct(control['pooled_return'])}，"
                        f"策略收益差 {_pct(control['strategy_minus_passive'])}。"
                    )
                for symbol, paired in wf.get("benchmark_consistency", {}).items():
                    if paired["status"] == "INCOMPLETE_PAIRS":
                        st.warning(f"{symbol} 仅有 {paired['covered']}/{paired['windows']} 窗可比，暂停计算胜率。")
                        continue
                    st.write(
                        f"相对 {symbol} 胜出 {paired['wins']}/{paired['windows']} 窗，"
                        f"平均超额 {_pct(paired['mean_excess'])}，最差超额 {_pct(paired['worst_excess'])}。"
                        f"历史筛查 {paired['status']}。"
                    )
                cols = st.columns(2)
                cols[0].metric("样本内收益", _pct(wf["in_sample"]["metrics"]["return"]))
                cols[1].metric("样本外合并收益", _pct(wf["pooled_metrics"]["return"]))
                st.dataframe(
                    [
                        {
                            "训练截止": fold["train_end"],
                            "检验起点": fold["test_start"],
                            "检验终点": fold["test_end"],
                            "收益": _pct(fold["metrics"]["return"]),
                            "最大回撤": _pct(fold["metrics"]["max_drawdown"]),
                            "成交": fold["fills"],
                        }
                        for fold in wf["folds"]
                    ],
                    hide_index=True,
                    width="stretch",
                )
            else:
                st.warning("样本外评估不可用 · " + wf.get("reason", "未执行"))
                if wf.get("reason") == "INSUFFICIENT_OOS_SAMPLE":
                    st.info("本次不足 189 个交易日，请勾选扩展历史，重新提交相同股票池。")
        else:
            st.warning("策略回放未完成，请检查行情和基准证据。")
        st.json(
            {
                "诊断": strategy.get("diagnostics", []),
                "行情异常": strategy.get("provider_failures", {}),
            },
            expanded=False,
        )
    with evidence:
        st.download_button(
            "下载研究报告 JSON",
            json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2),
            file_name=f"study-{report['run_id']}.json",
            mime="application/json",
        )
        st.json(report, expanded=False)


def _scenarios(service: ApplicationService, report: dict[str, Any], busy: bool) -> None:
    """Use the exact same read-only comparison as CLI and MCP, preserving saved inputs."""
    run_id = report["run_id"]
    with st.expander("同一快照重算 · 不重新取价"):
        st.caption("沿用原始股票池和截止时间。修改成本或策略不会更新旧报告，也不会冻结纸面信号。")
        with st.form("replay-" + run_id):
            names = sorted(service.study_strategies())
            original = report["parameters"]["strategy"]
            name = st.selectbox("对照策略", names, index=names.index(original) if original in names else 0)
            a, b = st.columns(2)
            fee = a.number_input("情景手续费（bp）", 0.0, 1000.0, float(report["parameters"]["fee_bps"]))
            slip = b.number_input("情景滑点（bp）", 0.0, 1000.0, 10.0)
            submit = st.form_submit_button("离线重算", disabled=busy)
        if submit:
            st.session_state.pop("same_snapshot", None)
            try:
                st.session_state.same_snapshot = service.research_scenario(run_id, name, fee, slip)
            except (OSError, TypeError, KeyError, ValueError):
                st.error("原始快照或报告未通过校验，请恢复该次研究的完整目录。")
        row = st.session_state.get("same_snapshot", {})
        if row.get("run_id") != run_id:
            return
        if row.get("status") == "READY":
            st.caption("当前展示上一次提交的情景。逐窗现金重置，窗口合并口径与连续回放分列。")
            items = []
            for key in ("baseline", "scenario"):
                case = row[key]
                params = case["parameters"]
                items.append({
                    "口径": "原条件" if key == "baseline" else "新条件",
                    "策略": params["strategy"], "手续费 bp": params["fee_bps"], "滑点 bp": params["slippage_bps"],
                    "净收益": _pct(case["net_return_after_costs"]), "最大回撤": _pct(case["metrics"].get("max_drawdown")),
                    "成本 USD": case["total_execution_cost_usd"], "成交笔数": case["fill_count"],
                })
            st.dataframe(items, hide_index=True, width="stretch")
            if row["paired_fold_returns"]:
                st.dataframe(row["paired_fold_returns"], hide_index=True, width="stretch")
            if row["paired_folds_truncated"]:
                st.warning("窗口列表已截短。请查阅原始报告的完整窗口。")
        else:
            st.warning("该快照无法完成对比。请检查样本长度与财报覆盖，再运行一份新研究。")
            st.json(row.get("scenario", row))
        st.download_button("下载情景 JSON", json.dumps(row, ensure_ascii=False, allow_nan=False, indent=2),
                           file_name=f"{run_id}-scenario.json", mime="application/json")


def market_study(service: ApplicationService, executor: ThreadPoolExecutor) -> None:
    state = st.session_state
    source = service.settings.market.source
    st.caption(
        f"当前数据源设置为 {source}。仅在提交后请求行情。历史数据可能经修订，无法证明当时可得。"
    )
    if source == "market_history":
        st.info(
            "Market History 免费预览最多 100 根日线。默认滚动检验需 126 日预热和 63 日检验，共需至少 189 日。请勾选下方扩展历史以运行逐窗对照。预览可用于排序、风险和历史回放。"
        )
    pending = state.get("study_job")
    if pending is not None and pending.done():
        del state["study_job"]
        state.pop("market_progress", None)
        try:
            state.study_result = pending.result()
        except InterruptedStudy:
            st.warning("已取消。再次提交同一股票池可复用仍有效的缓存，不会将中断任务标为已完成。")
        except Exception as exc:
            st.error(f"研究任务失败（{type(exc).__name__}），可检查数据源后重试。")
    busy = "study_job" in state
    with st.form("market_study"):
        tickers = st.text_input("美股代码（1–10 只，逗号分隔）", "AAPL, MSFT, JPM")
        choices = [
            row["name"]
            for row in service.research_strategies()
            if row["name"] not in {"quality", "value", "signal_consensus", "ai_rating"}
        ]
        columns = st.columns(4)
        strategy = columns[0].selectbox("回放策略", choices, index=choices.index("multi_factor"))
        top = columns[1].number_input("个股研究数量", 1, 5, 3)
        fee = columns[2].number_input("手续费（bp）", 0.0, 1000.0, 10.0)
        slip = columns[3].number_input("滑点（bp）", 0.0, 1000.0, 5.0)
        st.caption("price_strength 仅使用价格。filing_strength、earnings_core 及其 _buffer 版本还需要配置 SEC 联系方式。选股至少需要两只股票和 126 个交易日。")
        extended = (st.checkbox("使用 Market History 扩展历史（每个未缓存代码可能需 31 秒）")
                    if source == "market_history" else False)
        freeze_selection = st.checkbox("冻结选股篮子，供后续 63 个交易日的纸面观察（仅选股策略）")
        submit = st.form_submit_button("开始研究", type="primary", disabled=busy)
    if submit and not busy:
        try:
            symbols = normalize_symbols(re.split(r"[,，\s]+", tickers))
            if not 1 <= len(symbols) <= 10:
                raise ValueError("invalid symbol count")
        except ValueError:
            st.error("请填写 1 至 10 个有效美股代码。")
        else:
            state.pop("study_result", None)
            state.market_progress = StudyProgress()
            runner = ApplicationService(home=service.home, extended=extended, progress=state.market_progress)
            state.study_job = executor.submit(
                runner.study,
                symbols,
                top=int(top),
                strategy=str(strategy),
                freeze=bool(freeze_selection and strategy in SELECTORS),
                fee_bps=float(fee),
                slippage_bps=float(slip),
            )
            busy = True
    if busy:

        @st.fragment(run_every=2)
        def progress() -> None:
            if state.study_job.done():
                st.rerun()
            if "market_progress" in state:
                st.info("后台研究中 · " + state.market_progress.describe())
                if st.button("取消本次取数", disabled=state.market_progress.cancelled):
                    state.market_progress.cancel()
            else:
                st.info("后台研究中，每 2 秒检查一次进度。")
            st.button("刷新进度")

        progress()
    recent = service.research_recall()
    if recent.get("studies"):
        with st.expander("最近的市场研究 · 校验后打开"):
            for row in recent["studies"]:
                label = f"{row['cutoff'][:10]}　{', '.join(row['universe'])}　{row['study_status']}　{row['run_id'][:8]}"
                if st.button(label, key="recent-" + row["run_id"], disabled=busy):
                    try:
                        saved = service.study_report(row["run_id"])
                        if saved["status"] == "NO_REPORT":
                            st.warning("报告已移除。")
                        else:
                            state.study_result = saved
                    except (OSError, ValueError, KeyError, TypeError):
                        st.error("该报告校验失败，请恢复完整目录。")
    if recent.get("unverified_run_ids"):
        st.warning("有历史报告未通过校验。请恢复其完整目录后重试。")
    with st.form("load_study"):
        run_id = st.text_input("本地研究报告 ID", placeholder="32 位 run_id").strip().lower()
        load = st.form_submit_button("校验并读取报告", disabled=busy)
    if load and not busy:
        state.pop("study_result", None)
        try:
            saved = service.study_report(run_id)
            if saved["status"] == "NO_REPORT":
                st.warning("未找到指定的本地报告。")
            else:
                state.study_result = saved
        except (OSError, ValueError, KeyError, TypeError):
            st.error("报告 ID 不正确或文件完整性校验失败。")
    if "study_result" in state:
        _show_report(state.study_result)
        _scenarios(service, state.study_result, busy)
        if state.study_result.get("status") != "COMPLETED":
            st.warning("若服务限流，请按数据源提示等待后重新提交同一股票池。有效缓存可复用。若缺年报，请用真实姓名和邮箱设置 ALPHAMOSAIC_SEC_USER_AGENT，重启并运行扩展研究。")
        if (state.study_result.get("selection_forward") or {}).get("status") == "PENDING_HORIZON":
            with st.form("compare_selection"):
                followup = st.text_input("后续同池研究 ID").strip().lower()
                evaluate = st.form_submit_button("核对固定篮子")
            if evaluate:
                st.json(service.selection_forward(state.study_result["run_id"], followup))
