"""Interactive historical constituent comparison. Calculations live in the service."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from alphamosaic.core.service import ApplicationService

PAGE = "历史成分研究 · S&P 500"
COLORS = ["#91b0ec", "#889ab4", "#45dfc2", "#ffbe76", "#e48c94", "#b19bea", "#b2ce80", "#da9fd1"]


def percentage(x: float | None) -> str:
    return "—" if x is None else f"{x:.2%}"


def _draw(data: dict[str, Any], field: str, labels: list[str]) -> None:
    dates = data["dates"][251:] if field == "rolling" else data["dates"]
    figure = go.Figure()
    for name in labels:
        values = data[field][name]
        figure.add_trace(
            go.Scatter(
                x=dates,
                y=values,
                name=name,
                mode="lines",
                line={"color": COLORS[list(data["wealth"]).index(name) % len(COLORS)], "width": 2},
            )
        )
    figure.update_layout(
        template="plotly_dark",
        hovermode="x unified",
        height=400,
        paper_bgcolor="#101b2b",
        plot_bgcolor="#101b2b",
        legend={"orientation": "h"},
        margin={"t": 20, "l": 25, "r": 20, "b": 30},
        yaxis_tickformat=".2f" if field == "wealth" else ".1%",
    )
    st.plotly_chart(figure, width="stretch", key="sp500_" + field)


def _report(service: ApplicationService, run_id: str) -> None:
    base = service.archive_report(run_id)
    names = [s for s in base["metrics"] if s not in ("SPTR", "SPY", "SPY_BUY")]
    lead = base["representative"]
    st.caption(
        f"历史重建 · {base['settings']['start']} – {base['cutoff']} · {base['settings']['sessions']} 个交易日 · {run_id}"
    )
    st.write(f"固定起点 core_quality　/　本次稳定性排序代表 {lead}　/　{base['STRATEGY'][lead]}")
    a, b, c = st.columns([2, 1, 2])
    pick = a.selectbox("查看规则", names, index=names.index(lead), key=f"rule-{run_id}")
    bp = b.selectbox("单边成本 (bp)", [15, 30, 50, 20, 0])
    drop = c.checkbox("各规则剔除最大正贡献股", disabled=bp not in (15, 30)) and bp in (15, 30)
    if bp not in (15, 30):
        st.caption("剔除试验支持 15 和 30 bp。当前显示全部股票。")
    view = service.archive_scenario(run_id, pick, bp, drop, chart=True)
    item = view["comparison"][pick]
    columns = st.columns(4)
    for col, label, field in zip(
        columns,
        ("年化净收益", "相对 SPTR 年化差", "最大回撤", "单票最高权重（含漂移）"),
        ("cagr", "excess_cagr", "max_drawdown", "peak_active_weight_including_drift"),
        strict=True,
    ):
        col.metric(label, percentage(item[field]))
    if drop:
        st.info(
            f"已重新选股。{pick} 排除了 {', '.join(item['exclude'])}，各对照分别移除自身的最大正贡献股。"
        )
    if item["unpriced_exits"]:
        st.warning(
            f"此路径有 {item['unpriced_exits']} 次未定价退出。主表假设按最后账面值回收，非实际清算。完整 15 bp 基础组合全部损失情景年化 {percentage(item['loss_bound_cagr_15bp'])}。"
        )
    st.caption(
        "SPTR 为标普 500 美元总回报指数。SPY 为含息基金无摩擦对照，SPY_BUY 含买入成本。费用与滑点按买卖两侧成交额计，其他列为小数口径。"
    )
    labels = st.multiselect(
        "图表曲线",
        list(view["series"]["wealth"]),
        default=list(dict.fromkeys([pick, "SPTR", "SPY", "filing_strength_buffer"])),
    )
    field = st.radio("图表", ["净值倍数", "回撤", "滚动 252 日超额"], horizontal=True)
    _draw(
        view["series"],
        {"净值倍数": "wealth", "回撤": "drawdown", "滚动 252 日超额": "rolling"}[field],
        labels,
    )
    st.subheader("收益与成本")
    records = []
    for name, r in view["comparison"].items():
        records.append(
            {
                "规则": name,
                "年化": percentage(r["cagr"]),
                "年化差": percentage(r["excess_cagr"]),
                "最大回撤": percentage(r["max_drawdown"]),
                "胜年": r["annual_wins"],
                "累计换手倍数": r.get("turnover"),
                "手续费 USD": r.get("commission"),
                "滑点 USD": r.get("slippage"),
                "未定价": r.get("unpriced_exits"),
                "排除": ", ".join(r.get("exclude", [])),
            }
        )
    st.dataframe(records, width="stretch", hide_index=True)
    st.subheader("年度净收益")
    years = pd.DataFrame(view["annual"]).set_index("year")
    st.dataframe(years.style.format("{:.2%}"), width="stretch")
    st.download_button(
        "下载年度 CSV",
        years.to_csv().encode("utf-8-sig"),
        file_name=f"{run_id}-{bp}-annual.csv",
        mime="text/csv",
    )
    st.subheader("证据与限制")
    st.write(
        "全期已用于研发。按复权收盘重建下一收盘交易。未验证完整时点、实际开盘和退市清算。未启动前向观察。"
    )
    st.caption(
        "完整报告在本机，复制路径即可打开。查看年化差和失效条件请打开报告旁的 gates.json，封存条件见 scorecard.json。"
    )
    st.code(view["report"], language=None)
    st.json({k: v for k, v in view.items() if k not in ("series", "annual")}, expanded=False)
    with st.expander("基础情景统计与分块区间（15 bp，未剔除）"):
        st.json(base["metrics"][pick])


def screen(service: ApplicationService, executor: ThreadPoolExecutor) -> None:
    st.caption("真实历史档案　/　美元　/　动态成分　/　2015 – 2025　/　无交易权限")
    st.markdown(
        "比较**旧年报动量、缓冲版、盈利与趋势组合、SPY 与标普总回报指数**。已有报告可直接打开，无需重新联网。"
    )
    data = service.archive_location()
    state = st.session_state
    if "historical_task" in state and state.historical_task.done():
        task = state.pop("historical_task")
        try:
            receipt = task.result()
            if receipt["status"] == "READY":
                state["archive_id"] = receipt["run_id"]
                st.success("已生成新报告，可切换成本或导出年度结果。")
            else:
                st.warning("任务已取消，已完成的规则可续跑。")
        except Exception as exc:
            st.error(f"研究失败。{exc} 请检查档案文件与可用空间后重试。")
    runs = service.archive_runs()
    active = "historical_task" in state or any(r["status"] == "RUNNING" for r in runs)
    if active:

        @st.fragment(run_every=3)
        def progress() -> None:
            ongoing = [r for r in service.archive_runs() if r["status"] == "RUNNING"]
            if ("historical_task" in state and state.historical_task.done()) or (
                not ongoing and "historical_task" not in state
            ):
                st.rerun()
            if ongoing:
                st.info("运行中 · " + str(ongoing[0]["step"]))
                if st.button("取消本轮并保留检查点"):
                    service.archive_cancel(ongoing[0]["run_id"])
            else:
                st.info("任务正在等待研究线程。")

        progress()
    if data is None or not data.is_dir():
        st.warning(
            "未配置档案。将 ALPHAMOSAIC_ARCHIVE 指向经过校验的 LocalData 后重启。本机已有报告仍可查看。"
        )
    else:
        st.caption(f"本机档案　{data}")
        with st.expander("运行新的历史研究", expanded=not runs):
            full = st.checkbox("运行全部登记试验（耗时较长）")
            st.caption(
                "快速模式包含固定起点、large_profit、earnings_core、旧年报与缓冲、简单动量和两类基准。完整模式增加全部挑战者、时序验证、反证与信号诊断。"
            )
            if st.button("运行历史对照", disabled=active, type="primary"):
                state.historical_task = executor.submit(service.archive_study, full)
                st.rerun()
            for r in runs:
                if r["status"] in ("CANCELLED", "INTERRUPTED", "FAILED"):
                    st.caption(str(r["step"]))
                    if st.button("续跑 " + r["run_id"], disabled=active):
                        state.historical_task = executor.submit(
                            service.archive_study, r["full"], r["run_id"]
                        )
                        st.rerun()
    choices = [r["run_id"] for r in runs if r["status"] == "READY"]
    if choices:
        selected = st.selectbox("已完成的研究", choices, key="archive_id")
        try:
            _report(service, str(selected))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            st.error(f"无法校验报告。{exc} 请恢复完整报告或重新运行。")
    with st.expander("独立观察计划 · 仅检查元数据"):
        forward = service.archive_forward()
        st.write(f"观察状态　{forward['status']}")
        st.caption("固定主候选 core_quality · 2027–2032 · 期满前不查看收益。本页只读，不启动采集或冻结信号。")
        st.json(forward, expanded=False)
    with st.expander("策略注册表"):
        st.dataframe(service.archive_strategies(), hide_index=True, width="stretch")
