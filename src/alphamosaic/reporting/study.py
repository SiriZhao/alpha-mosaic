"""Readable research digest alongside complete local evidence and event ledgers."""

from typing import Any


def _pct(value: float | None) -> str:
    return f"{value:.2%}" if value is not None else "—"


def render_study(study: dict[str, Any]) -> str:
    strategy = study["strategy"]
    result = strategy.get("result", {})
    walk = result.get("walk_forward", {})
    lines = [
        "# AlphaMosaic · 组合研究",
        "",
        f"数据截止 {study['cutoff']} · {study['acceptance']} · {study['status']}",
        f"研究编号 `{study['run_id']}` · 标的池 {', '.join(study['universe'])}",
        "",
        "## 候选与证据",
        "",
        "按横截面分位数加权，缺失项没有分值。覆盖率按含基本面在内的扩展因子权重计算。分数不代表上涨概率。",
        "",
        "| 排名 | 标的 | 评分 | 63 日动量 | 相对 SPY | 年化波动 | 最大回撤 | 覆盖率 |",
        "|---:|---|---:|---:|---:|---:|---:|---:|",
    ]
    for row in study["ranking"]:
        factors = row["factors"]
        values = [_pct(factors[name]) for name in ("momentum_63d", "relative_strength_spy_63d", "volatility_63d", "max_drawdown")]
        lines.append(f"| {row['rank']} | {row['ticker']} | {row['score']:.3f} | " + " | ".join(values) + f" | {_pct(row['factor_coverage'])} |")
    for symbol, reasons in study["exclusions"].items():
        lines.append(f"\n排除 {symbol} · {', '.join(reasons)}")
    for decision in study["research"]:
        signal = decision["fused_signal"]
        lines.extend(["", f"### {decision['symbol']} · {signal['direction']}",
                      "", *[f"- {line}" for line in signal["rationale"]],
                      "- 风险项 " + " / ".join(decision["downside_risks"]),
                      "- 缺失字段 " + ", ".join(next(r["missing_fields"] for r in study["ranking"] if r["ticker"] == decision["symbol"]))])
    selection = study.get("selection")
    if selection:
        forward = study["selection_forward"]
        lines.extend([
            "", "## 截止日选股", "",
            "下表是截止时可用数据形成的研究篮子。历史窗口会按各自的日期重新排序。", "",
            "| 标的 | 目标占比 | 排名分 | 跳过最近 21 日的动量 | 年报编号 |",
            "|---|---:|---:|---:|---|",
        ])
        for item in selection["ranked"]:
            symbol = item["symbol"]
            lines.append(
                f"| {symbol} | {_pct(selection['weights'].get(symbol, 0.0))} | {item['score']:.3f} | "
                f"{_pct(item['momentum_125_skip_21'])} | {item.get('accession', '—')} |"
            )
        if buffer := selection.get("buffer"):
            kept = "、".join(buffer["retained"]) or "无"
            lines.append(f"\n按上期研究目标保留 {kept}。本次保留范围至第 {buffer['rank_limit']} 名。")
        for name, reason in selection["excluded"].items():
            lines.append(f"\n排除 {name} · {reason}")
        lines.extend(["", f"前向观察 `{forward['status']}`。"])
        if forward["status"] == "PENDING_HORIZON":
            lines.append(f"固定篮子从 {forward['entry_session']} 开盘观察至 {forward['end_session']} 收盘。到期前收益为空。")
    risk = study["portfolio"]
    if risk["status"] == "COMPUTED":
        shock = risk["worst_5_session_window"]
        lines.extend(["", "## 等权组合风险", "",
                      f"最近 63 个交易日的年化波动为 {_pct(risk['annualized_volatility'])}，期初等权持有的最大回撤为 {_pct(risk['buy_and_hold_max_drawdown'])}。",
                      f"最差五日区间为 {shock['start']} 至 {shock['end']}，价格收益 {_pct(shock['return'])}，未扣交易成本。",
                      "", "| 标的 | 方差贡献 |", "|---|---:|",
                      *[f"| {name} | {_pct(value)} |" for name, value in risk["variance_contribution"].items()]])
    lines.extend(["", "## 策略历史重放", "",
                  f"按扫描前声明的完整股票池重放 {study['parameters']['strategy']}，不使用本次候选排名回选历史股票。",
                  f"单边费率 {study['parameters']['fee_bps']} bp，滑点 {study['parameters']['slippage_bps']} bp。"])
    if result:
        metrics = result["metrics"]
        lines.extend([
            f"共 {result['observations']} 个交易日，模拟成交 {result['fill_count']} 次，成本合计 {result['total_execution_cost_usd']:.2f} 美元。",
            "", "| 时段 | 价格口径净收益 | 最大回撤 | 年化波动 |", "|---|---:|---:|---:|",
        ])
        for title, values in [("完整时段", metrics), ("初始样本", walk.get("in_sample", {}).get("metrics", {})), ("滚动样本外", walk.get("pooled_metrics", {}))]:
            lines.append(f"| {title} | {_pct(values.get('return'))} | {_pct(values.get('max_drawdown'))} | {_pct(values.get('volatility'))} |")
        lines.extend(["", f"滚动验证 {walk.get('status')}，共 {len(walk.get('folds', []))} 个完整窗口，各窗口重新初始化现金。"])
        if walk.get("reason"):
            lines.append(f"样本不足或不可用 · {walk['reason']}。完整滚动验证至少需要 189 个交易日。")
        for symbol, values in result["benchmarks"].items():
            lines.append(f"- {symbol} 完整时段无摩擦价格收益 {_pct(values['return'])}，策略超额 {_pct(values['excess_return'])}。")
        control = walk.get("same_universe_control", {})
        if control.get("status") == "COMPUTED":
            lines.append(
                f"- 同池等权买入持有按相同成本和窗口重置，复合净收益 {_pct(control['pooled_return'])}，"
                f"策略相对它的收益差为 {_pct(control['strategy_minus_passive'])}。"
            )
        elif control:
            lines.append(f"- 同池买入持有对照不可用 · {control['status']}。")
        for symbol, paired in walk.get("benchmark_consistency", {}).items():
            if paired["status"] == "INCOMPLETE_PAIRS":
                lines.append(f"- {symbol} 仅有 {paired['covered']}/{paired['windows']} 窗可比，不计算胜率。")
                continue
            interval = paired["mean_excess_block_ci95"]
            bounds = (f"均值的 95% 分块重采样区间为 {_pct(interval[0])} 至 {_pct(interval[1])}。"
                      if interval else "区间估计要求有成交且至少有 20 个完整 63 日窗口。")
            lines.append(
                f"- 滚动样本外相对 {symbol} 严格胜出 {paired['wins']}/{paired['windows']} 窗，"
                f"平均超额 {_pct(paired['mean_excess'])}，最差超额 {_pct(paired['worst_excess'])}。"
                f"{bounds} 历史筛查结果 `{paired['status']}`。"
            )
        lines.extend(["", "详见 [重放台账](replay.json) 和 [研究数据](study.json)。"])
    else:
        lines.append("评价未完成 · " + " / ".join(strategy.get("diagnostics", [])))
    for symbol, reason in strategy.get("provider_failures", {}).items():
        lines.append(f"- {symbol} · {reason}")
    lines.extend(["", "## 解释边界", "",
                  "历史数据可能修订，未认证为时点数据。当前存续股票池存在幸存者偏差，复权、分红和退市历史可能不完整。样本外重放不能证明未来收益。",
                  "仅供研究，无真实交易。— 表示数据不可用。", "",
                  "[扫描与数据来源](report.md) · [完整快照](report.json) · [文件校验](sha256.json)"])
    return "\n".join(lines) + "\n"
