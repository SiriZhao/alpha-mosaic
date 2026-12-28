"""Read-only, matched scenario projections for CLI, local UI and MCP."""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

import pandas as pd

Record = dict[str, Any]


def _display(value: Any) -> Any:
    """Bound the compact protocol view. Full precision remains in the verified report."""
    if isinstance(value, dict):
        return {key: _display(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_display(item) for item in value]
    return round(value, 10) if isinstance(value, float) else value


def _chart(frame: pd.DataFrame, ref: str) -> dict[str, Any]:
    equity = (frame + 1).cumprod()
    peak = equity.cummax().clip(lower=1)
    trailing = equity / equity.shift(252) - 1
    trailing.iloc[251] = equity.iloc[251] - 1
    excess = trailing.sub(trailing[ref], axis="index")
    return {
        "dates": pd.DatetimeIndex(frame.index).strftime("%Y-%m-%d").tolist(),
        "wealth": equity.to_dict("list"),
        "drawdown": (equity / peak - 1).to_dict("list"),
        "rolling": excess.iloc[251:].to_dict("list"),
    }


def scenario(
    folder: Path, result: Record, peers: list[str], bp: int, drop: bool, chart: bool
) -> Record:
    base = pd.read_csv(folder / "returns.csv.gz", index_col="date", parse_dates=True)
    paths = pd.DataFrame(base[["SPTR", "SPY"]]).copy()
    overview = {}
    label = "base" if bp == 15 else f"cost_{bp}"
    for name in peers:
        store = folder / name
        choices = json.loads((store / "cases.json").read_bytes())["cases"]
        tag = label
        if drop and name != "SPY_BUY":
            tag = (
                "drop_1"
                if bp == 15
                else ("cost_30_drop_own" if "cost_30_drop_own" in choices else "cost_30_drop_1")
            )
        if tag not in choices:
            raise ValueError("No positive contributor to remove")
        row = choices[tag]
        returns = pd.read_parquet(store / "paths.parquet", columns=[tag])
        if not returns.index.equals(base.index):
            raise ValueError("Misaligned comparison paths")
        paths[name] = returns[tag]
        overview[name] = {
            key: row[key]
            for key in (
                "cagr",
                "excess_cagr",
                "max_drawdown",
                "commission",
                "slippage",
                "ending_nav",
                "turnover",
                "unpriced_exits",
                "exclude",
                "peak_active_weight_including_drift",
            )
        }
        overview[name]["cost_drag_vs_zero"] = (
            choices["cost_0"]["cagr"] - row["cagr"] if not drop else None
        )
        overview[name]["top_three"] = list(row["top"].items())[:3]
        overview[name]["delta_from_base_cagr"] = row["cagr"] - choices["base"]["cagr"]
        overview[name]["loss_bound_cagr_15bp"] = choices.get("loss", choices["base"])["cagr"]
    for name in ("SPTR", "SPY"):
        rec = result["metrics"][name]
        overview[name] = {key: rec[key] for key in ("cagr", "excess_cagr", "max_drawdown")}
    years = (1 + paths).groupby(pd.DatetimeIndex(paths.index).strftime("%Y")).prod() - 1
    wins = years.gt(years.SPTR, axis=0).sum()
    for name in paths:
        overview[name]["annual_wins"] = int(wins[name])
    projection = {
        "strategy": peers[0],
        "one_way_bp": bp,
        "exclude_top_per_rule": drop,
        "comparison": overview,
        "annual": [{"year": int(str(y)), **row.to_dict()} for y, row in years.iterrows()],
        "sources": [
            "^SP500TR USD INDEX • Yahoo Finance",
            "S&P constituents and SPY adj_close • Johnbrick123",
            "Dated CIK • riazarbi",
            "Original 10-K • SEC FSDS via syncster-data",
        ],
        "limits": [
            "SEEN_DEVELOPMENT",
            "NEXT_CLOSE_RECONSTRUCTED",
            "PIT_NOT_VERIFIED",
            "LAST_MARK_RECOVERY_SCENARIO",
            "EXCLUSIONS_DIAGNOSTIC_ONLY",
            "NO_INDEPENDENT_SAMPLE",
        ],
        "baseline_verdict": result["STRATEGY"].get(peers[0], "BENCHMARK"),
        "start": result["settings"]["start"],
        "sessions": len(paths),
        "protocol": result["protocol"],
        "code": result["code"],
    }
    projection = _display(projection)
    projection["display_decimals"] = 10
    if chart:
        projection["series"] = _chart(paths, "SPTR")
    return projection


def _story(folder: Path, result: Record) -> str:
    """Narrative, chart and stresses computed from the exact compared paths."""
    lead = result["representative"]
    rules = result["metrics"]
    selected = rules[lead]
    stress = result["stress"][lead]
    simple = max(
        (
            s
            for s in (
                "filing_strength",
                "filing_strength_buffer",
                "momentum",
                "price_strength",
                "earnings_core",
                "earnings_core_buffer",
                "multi_factor",
                "diversified_tilt",
                "equal_pool",
                "equal_covered",
                "equal_issuer",
            )
            if s in rules
        ),
        key=lambda s: rules[s]["cagr"],
    )
    compare = list(
        dict.fromkeys(
            [
                lead,
                simple,
                result["primary"],
                "filing_strength",
                "filing_strength_buffer",
                "SPY",
                "SPTR",
            ]
        )
    )
    paths = pd.read_csv(folder / "returns.csv.gz", index_col="date")
    colors = ["#51dfc4", "#b8c9ff", "#f6b873"]
    drawn = list(dict.fromkeys([lead, "SPTR", simple]))
    chart_frame = paths[drawn]
    if not isinstance(chart_frame, pd.DataFrame):
        raise ValueError("Archive charts require a table of aligned series")
    series = _chart(chart_frame, "SPTR")
    legend = "　".join(f'<b style="color:{colors[j]}">{name}</b>' for j, name in enumerate(drawn))
    plots = []
    for k, label in (
        ("wealth", "累计净值倍数"),
        ("drawdown", "从前高回撤"),
        ("rolling", "滚动 252 日相对 SPTR 收益差"),
    ):
        data = series[k]
        lo = min(0.0, min(min(values) for values in data.values()))
        hi = max(0.0, max(max(values) for values in data.values()))
        if hi <= lo:
            hi = lo + 1
        marks = []
        for j in range(5):
            v = lo + (hi - lo) * j / 4
            t = f"{v:.2f}×" if k == "wealth" else f"{v:.1%}"
            marks.append(
                f'<line x1="86" y1="{218 - 48 * j}" x2="972" y2="{218 - 48 * j}" stroke="#30414d"/><text x="72" y="{223 - 48 * j}" text-anchor="end">{t}</text>'
            )
        for j, name in reversed(list(enumerate(drawn))):
            values = data[name]
            if k == "rolling" and name == "SPTR":
                marks.append(
                    f'<line x1="86" y1="{218 - 192 * (0 - lo) / (hi - lo):.2f}" x2="972" y2="{218 - 192 * (0 - lo) / (hi - lo):.2f}" stroke="#b8c9ff" stroke-dasharray="4 4"/>'
                )
                continue
            coords = " ".join(
                f"{86 + i * 886 / (len(values) - 1):.2f},{218 - 192 * (v - lo) / (hi - lo):.2f}"
                for i, v in enumerate(values)
            )
            marks.append(
                f'<polyline stroke="{colors[j]}" fill="none" stroke-width="{2.6 if j == 0 else 1.6}" stroke-linejoin="round" points="{coords}"><title>{name}</title></polyline>'
            )
        dates = series["dates"][-len(data[lead]) :]
        for j in range(5):
            ix = round((len(dates) - 1) * j / 4)
            marks.append(
                f'<text x="{86 + 886 * j / 4}" y="246" text-anchor="middle">{dates[ix][:7]}</text>'
            )
        plots.append(
            f'<details {"open" if k == "wealth" else ""}><summary>{label}</summary><figure><svg viewBox="0 0 1020 260" role="img" aria-label="{label}">{"".join(marks)}</svg></figure></details>'
        )
    years: dict[str, dict[str, Any]] = {}
    for r in result["annual"]:
        if r["strategy"] in compare:
            years.setdefault(r["start"][:4], {})[r["strategy"]] = r["return"]
    yearly = (
        "<thead><tr><th>年份</th>"
        + "".join(f"<th>{n}</th>" for n in compare)
        + "</tr></thead><tbody>"
    )
    for year, data_row in years.items():
        vals = "".join(
            f'<td class="{"above" if data_row[n] > data_row["SPTR"] else "below" if data_row[n] < data_row["SPTR"] else ""}">{data_row[n]:.2%}</td>'
            for n in compare
        )
        yearly += f"<tr><td>{year}</td>{vals}</tr>"
    yearly += "</tbody>"

    def pp(x: Any) -> str:
        return "未取得" if x is None else f"{x * 100:+.2f} 个百分点"

    def number(x: Any) -> str:
        return "未取得" if x is None else f"{x:.3f}"

    cases = json.loads((folder / lead / "cases.json").read_bytes())["cases"]
    removed_at_30 = cases.get("cost_30_drop_own", cases.get("cost_30_drop_1", {})).get(
        "exclude", []
    )
    drop_label = "、".join(removed_at_30) or "最大正贡献股"
    pressure = []
    for tag, title in (
        ("base", "基础成本 15 bp"),
        ("cost_30", "单边 30 bp"),
        ("cost_50", "单边 50 bp"),
        ("drop_1", "剔除最大正贡献股"),
        ("drop_2", "剔除第二大"),
        ("drop_3", "剔除第三大"),
        ("drop_three", "同时剔除前三大"),
        (
            "cost_30_drop_own" if "cost_30_drop_own" in cases else "cost_30_drop_1",
            "30 bp 再剔除第一",
        ),
        ("loss", "未定价资产全部损失"),
        ("integer_proxy", "1 万美元整数目标近似"),
        ("impact", "冲击与成交上限"),
        ("phase_7", "调仓后移 7 日"),
        ("phase_14", "调仓后移 14 日"),
    ):
        row = cases.get(tag)
        if not row or "cagr" not in row:
            continue
        exclusion = ", ".join(row["exclude"]) or "—"
        pressure.append(
            f"<tr><td>{title}</td><td>{exclusion}</td><td>{row['cagr']:.2%}</td><td>{pp(row['excess_cagr'])}</td><td>{row['max_drawdown']:.2%}</td><td>{row['commission'] + row['slippage']:,.2f}</td><td>{row['unpriced_exits']}</td></tr>"
        )
    cagr_ci = selected["cagr_ci95"]
    interval = (
        "未取得" if not cagr_ci else f"{cagr_ci[0] * 100:+.2f} 至 {cagr_ci[1] * 100:+.2f} 个百分点"
    )
    return f"""
    <header><span>探索代表　{lead}</span><span>{result["STRATEGY"][lead]}　/　独立样本尚未验证</span></header>
    <section class="cards">
    <article>费后年化<strong>{selected["cagr"]:.2%}</strong>SPTR　{rules["SPTR"]["cagr"]:.2%}</article>
    <article>年化差 · 百分点<strong>{selected["excess_cagr"] * 100:+.2f}</strong>最低要求　+3.00</article>
    <article>最大回撤<strong>{selected["max_drawdown"]:.2%}</strong>SPTR　{rules["SPTR"]["max_drawdown"]:.2%}</article>
    <article>63 日胜场<strong>{selected["wins"]} / {selected["windows"]}</strong>胜率要求　75%</article>
    </section>
    <p>提高到 30 bp 后，{lead} 相对 SPTR 年化差为 <b>{pp(stress["excess_30bp"])}</b>。再剔除 {drop_label} 后为 <b>{pp(stress["without_top_at_30bp"])}</b>。未定价资产按零回收估计时，15 bp 年化差为 {pp(stress["zero_recovery_excess"])}。</p>
    <p>信息比率 {number(selected["information_ratio"])}，跟踪误差 {selected["tracking_error"]:.2%}。同步分块重采样的年化差 95% 区间为 {interval}。窗口均值检验的家族校正 p 为 {number(selected["p_adjusted"])}。全部样本已见，不能证明可重复的选股超额。</p>
    <h2>从 10 万美元开始</h2>
    <p>{legend}</p>
    <p>图中展示本批年化最高的简单对照 {simple}，只作事后描述。10 股集中对照沿用旧仓位限制，可能超过新规则的 5% 目标上限。</p>
    {"".join(plots)}
    <h2>哪些条件会改变结果</h2>
    <p>{lead} 的买卖费用与滑点按实际重建金额汇总。整数目标使用供应商收盘近似。剔除后重新选股及计算全路径。金额单位为美元。</p>
    <div><table><thead><tr><th>压力情景</th><th>排除</th><th>净年化</th><th>相对 SPTR</th><th>最大回撤</th><th>费用及滑点</th><th>未定价</th></tr></thead><tbody>{"".join(pressure)}</tbody></table></div>
    <h2>逐年净收益</h2><p>青色为高于 SPTR，橙色为低于 SPTR，最后一列为含息指数。</p>
    <div><table>{yearly}</table></div>
    <h2>全部对照与门槛</h2>
    """


def render(folder: Path, result: Record) -> None:
    """Offline report with local links; no CDN and no raw observations in the distribution."""
    rows = []
    metrics = result["metrics"]
    for name, value in metrics.items():
        stress = result["stress"].get(name, {})
        title = html.escape(name)
        if name not in ("SPY", "SPTR"):
            title = f'<a href="{title}/cases.json">{title}</a>'

        def pct(x: Any) -> str:
            return "—" if x is None else f"{x:.2%}"

        fields = [
            title,
            pct(value["cagr"]),
            pct(value["excess_cagr"]),
            pct(value["max_drawdown"]),
            pct(value["volatility"]),
            f"{value['wins']}/{value['windows']}",
            pct(stress.get("excess_30bp")),
            pct(stress.get("without_top_stock")),
            str(value.get("unpriced_exits", "—")),
            result["STRATEGY"].get(name, "基准"),
        ]
        rows.append("<tr>" + "".join(f"<td>{x}</td>" for x in fields) + "</tr>")
    links = " ".join(
        f'<a href="{f}">{f}</a>'
        for f in (
            "summary.csv",
            "data_coverage.json",
            "coverage.csv",
            "decision_inputs.parquet",
            "annual.csv",
            "windows.csv",
            "rolling.csv",
            "scenarios.csv",
            "gates.json",
            "scorecard.json",
            "inference.json",
            "factor_regression.json",
            "registry.json",
            "returns.csv.gz",
            "predictability.csv",
            "outer.json",
        )
        if (folder / f).exists()
    )
    page = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>AlphaMosaic | 历史成分研究</title>
<style>body{{margin:auto;max-width:1140px;padding:3vw 4vw;background:#101922;color:#eef5fc;font:16px/1.6 system-ui}}
h1{{font-size:clamp(25px,4vw,46px)}} b,a{{color:#83e4cf}} a{{margin-right:.6em}} p{{max-width:75ch}}
div{{overflow:auto;max-height:75vh}}table{{border-spacing:0;width:100%;font:14px/1.45 system-ui}}
td,th{{border-bottom:1px solid #294253;padding:10px;text-align:right;white-space:nowrap}}
th{{position:sticky;top:0;background:#233346}}td:first-child,th:first-child{{text-align:left}}
tr:hover{{background:#203846}}code{{overflow-wrap:anywhere;color:#abc3d9}}
header{{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;border-top:1px solid #325165;padding:20px 0 12px;font-weight:600}}
.cards{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}}article{{padding:20px;background:#192936;border-radius:8px;font-size:14px;color:#b4c6d7}}
strong{{display:block;font-size:clamp(24px,2.1vw,32px);color:#fafffe;margin:6px 0;font-variant-numeric:tabular-nums}}
details{{border-block-end:1px solid #30424f}}summary{{cursor:pointer;padding:12px 0;color:#a8e5df}}figure{{margin:0;overflow-x:auto}}
svg{{width:100%;min-width:610px}}text{{fill:#b3cadd;font:15px system-ui}}h1{{margin:.2em 0}}h2{{font-size:24px;margin:1.75em 0 .4em}}
p{{color:#c3d2df}}.above{{color:#83e4cf}}.below{{color:#ffb788}}th{{z-index:1}}td{{font-variant-numeric:tabular-nums}}
a{{display:inline-block;overflow-wrap:anywhere}}@media(max-width:750px){{.cards{{grid-template-columns:repeat(2,1fr)}}article{{padding:12px;font-size:13px}}body{{font-size:15px}}}}
</style>
<b>AlphaMosaic　/　2015 – 2025　·　USD</b>
<h1>历史成分与标普总回报</h1><code>{folder.name}</code>
<p>固定起点 <b>core_quality</b>。按登记的风险和稳定性规则选出本轮代表。用次日复权收盘价重建交易，未定价退出暂按末次账面值回收。</p>
{_story(folder, result)}
<p>
{"全部登记试验" if result["full"] else "快速复核子集，不能给出家族统计资格"}。每个策略名链接到逐项压力测试。收益均为个人所得税前、买卖各扣 15 bp 的连续重建。30 bp 列及剔除最大正贡献股列显示相对 SPTR 的年化差。</p>
<p>SPTR 为含息指数，SPY 为含息基金的无交易摩擦对照，SPY_BUY 含买入成本。未定价列为按最后账面值回收的假设次数，全部损失结果见对应 loss 情景。
复权收盘只用于下一收盘重建，未认证真实开盘和清算。全部历史已见，未获独立验证。<b>NO_DEMONSTRATED_ALPHA</b></p>
<div><table><thead><tr><th>规则</th><th>年化</th><th>年化差</th><th>最大回撤</th><th>波动率</th><th>63 日胜场</th><th>30 bp</th><th>剔除第一</th><th>未定价</th><th>结论</th></tr></thead>
<tbody>{"".join(rows)}</tbody></table></div><h2>计算依据与证据</h2>{links}
<p>静态报告不联网。若要更换情景，请打开本机终端的“历史成分研究”。完整独立验证期见 scorecard.json。</p></html>"""
    (folder / "index.html").write_text(page, "utf-8")
