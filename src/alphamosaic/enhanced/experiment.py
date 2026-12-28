"""Run every registered path without changing the ordinary study defaults."""

from __future__ import annotations

import hashlib
import json
import platform
from collections.abc import Callable
from importlib.metadata import version
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from alphamosaic.enhanced.allocation import Allocator
from alphamosaic.enhanced.archive import read_panel
from alphamosaic.enhanced.forward import signal_digest
from alphamosaic.enhanced.ledger import Costs, Market, Replay
from alphamosaic.enhanced.reference import (
    CANDIDATES,
    CONTROLS,
    HOLDOUT,
    HOLDOUT_ID,
    PROTOCOL_ID,
    SPEC,
    factors,
    regression,
    total_return,
)
from alphamosaic.enhanced.signals import diagnostics, feature_book, train
from alphamosaic.enhanced.statistics import OFFICIAL, analyze, assess

# A convenience view of the frozen family. Never used to qualify a full comparison.
FOCUS = (
    "SPY_BUY",
    "filing_strength",
    "filing_strength_buffer",
    "momentum",
    "earnings_core",
    "core_quality",
    "large_profit",
)
ALL = tuple(x for x in (*CONTROLS, *CANDIDATES) if x != "SPY")


def sha(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def write(path: Path, data: Any) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2), encoding="utf-8"
    )


def fingerprint() -> str:
    base = Path(__file__).parent
    paths = [
        base / f"{name}.py"
        for name in (
            "allocation",
            "archive",
            "signals",
            "ledger",
            "reference",
            "experiment",
            "statistics",
        )
    ] + [base.parent / "backtesting" / f"{name}.py" for name in ("tilts", "selection", "models")]
    return hashlib.sha256(
        b"".join(f.read_bytes().replace(b"\r\n", b"\n") for f in paths)
    ).hexdigest()


def load(root: Path, cache: Path, progress: Callable[[str], None]) -> Market:
    panel = read_panel(root, cache=cache, progress=progress)
    first = int(panel.days.searchsorted("2015-01-01"))
    last = int(panel.days.searchsorted("2026-01-01"))
    supplement = root / "supplement"
    if supplement.is_symlink() or supplement.is_junction():
        raise ValueError("Use the verified supplement directory inside the archive")
    benchmark = total_return(supplement, pd.DatetimeIndex(panel.days[first - 1 : last]))
    panel.metadata["panel_reference"] = panel.metadata.pop("benchmark", "SPY_ADJUSTED_CLOSE")
    panel.metadata.update(
        benchmark="SPTR",
        benchmark_status=OFFICIAL,
        benchmark_provider="Yahoo Finance ^SP500TR USD INDEX, third-party historical close",
        benchmark_marks=len(benchmark),
        benchmark_alignment="XNYS_PLUS_OPENING_MARK",
        supplement_sha256=SPEC["supplement_sha256"],
        supplement_revision_history="NOT_VERIFIED",
        supplement_retrieval_date_utc="2026-12-27",
        implementation_versions={
            "python": platform.python_version(),
            **{
                name: version(name) for name in ("numpy", "pandas", "pyarrow", "exchange-calendars")
            },
        },
        experiment_input_sha256=hashlib.sha256(
            json.dumps(
                [panel.digest, SPEC["supplement_sha256"]], sort_keys=True, separators=(",", ":")
            ).encode()
        ).hexdigest(),
    )
    signals = feature_book(panel, list(range(first - 2, last - 1, 7)), cache, progress)
    return Market(panel, first, last, benchmark, signals, progress)


def cagr(daily: np.ndarray) -> float:
    return float(np.expm1(np.log1p(daily).mean() * 252))


def summary(path: Replay, benchmark: float) -> dict[str, Any]:
    annual = cagr(path.returns)
    curve = np.r_[1.0, path.equity]
    return {
        **path.summary,
        "cagr": annual,
        "excess_cagr": annual - benchmark,
        "max_drawdown": float((curve / np.maximum.accumulate(curve) - 1).min()),
    }


def trial(
    m: Market,
    folder: Path,
    name: str,
    progress: Callable[[str], None],
    cancel: Callable[[], None],
    *,
    full: bool,
) -> None:
    """One resumable checkpoint including all its diagnostics. No selection here."""
    ref = cagr(m.benchmark[1:] / m.benchmark[:-1] - 1)
    dates = list(range(m.first - 2, m.last - 1, 21))
    daily = {}
    cases = {}
    models: dict[frozenset[str], dict] = {}
    folds = []

    def simulate(
        label: str, bp: float = 15.0, phase: int = 0, omit: tuple[str, ...] = (), **kwargs: Any
    ) -> Replay:
        nonlocal folds
        cancel()
        progress(f"{name} / {label}")
        excluded = frozenset(omit)
        if name == "ridge" and excluded not in models:
            models[excluded], evidence = train(m.panel, m.book, dates, excluded)
            if not omit:
                folds = evidence
        rule = Allocator(name, excluded, models.get(excluded, {}))
        cost = Costs(total_bp=bp, fee_bp=min(10.0, bp), **kwargs)
        result = m.run(rule, cost, phase, folder if label == "base" else None, cancel)
        daily[label] = result.returns
        cases[label] = {
            **summary(result, ref),
            "exclude": list(omit),
            "bp": bp,
            "phase": phase,
            **kwargs,
        }
        return result

    base = simulate("base")
    names = tuple(s for s, x in base.summary["top"].items() if x > 0)[:3]
    for bp in (0, 20, 30, 50):
        simulate(f"cost_{bp}", bp)
    if base.summary["unpriced_exits"]:
        simulate("loss", zero_recovery=True)
    if name != "SPY_BUY":
        for phase in (7, 14):
            simulate(f"phase_{phase}", phase=phase)
        for k, s in enumerate(names):
            simulate(f"drop_{k + 1}", omit=(s,))
        if names:
            simulate("drop_three", omit=names)
            simulate("cost_30_drop_1", 30, omit=(names[0],))
            if list(cases["cost_30"]["top"])[:1] != list(names[:1]) and cases["cost_30"]["top"]:
                simulate("cost_30_drop_own", 30, omit=(next(iter(cases["cost_30"]["top"])),))
    if name == "core_quality" or (full and name in CANDIDATES):
        simulate("interest", interest=0.02)
        simulate("impact", capacity=True)
        try:
            simulate("integer_proxy", integer=True, initial=10000.0)
        except ValueError as exc:
            if "Missing provider close" not in str(exc):
                raise
            cases["integer_proxy"] = {"status": "BLOCKED", "reason": str(exc)}
    # Net break-even bracket, with exact replays to 1 bp for profitable cases.
    lower, upper = 0.0, 200.0
    if cases["cost_0"]["excess_cagr"] <= 0:
        bracket = {"status": "NO_EDGE_AT_ZERO"}
    else:
        if summary(simulate("cost_200", 200.0), ref)["excess_cagr"] > 0:
            bracket = {"status": "ABOVE_200_BP"}
        else:
            while upper - lower > 1:
                mid = (upper + lower) / 2
                case = f"breakeven_{mid}"
                simulate(case, mid)
                if cases[case]["excess_cagr"] > 0:
                    lower = mid
                else:
                    upper = mid
            bracket = {"status": "LOCAL_CROSSING_BP", "low": lower, "high": upper}
    pd.DataFrame(daily, index=m.panel.days[m.first : m.last]).to_parquet(folder / "paths.parquet")
    write(folder / "cases.json", {"cases": cases, "folds": folds, "breakeven": bracket})
    write(folder / "complete.json", {p.name: sha(p) for p in folder.iterdir() if p.is_file()})


def coverage(m: Market, folder: Path) -> None:
    """Store contemporaneous eligibility and signal provenance separately from future labels."""
    counts = []
    features = []
    for i, table in sorted(m.book.items()):
        date = str(m.panel.date_at(i))
        active = table.loc[table.chosen]
        counts.append(
            {
                "date": date,
                "fill_session": str(m.panel.date_at(i + 1)),
                "members": int(m.panel.member[i].sum()),
                "continuous_126": len(table),
                "dated_annuals": int(table.cik.notna().sum()),
                "quarantined": int((table.class_rule == "AMBIGUOUS_126D_CIK").sum()),
                "id_fallback_classes": int((table.class_rule == "ID_FALLBACK").sum()),
                "eligible_issuers": len(active),
                "positive_two_years": int((active.floor > 0).sum()),
                "known_sector": int(active.sector.notna().sum()),
                "phase": (i - (m.first - 2)) % 21,
            }
        )
        features.append(table.reset_index().assign(signal_date=date))
    pd.DataFrame(counts).to_csv(folder / "coverage.csv", index=False)
    pd.concat(features, ignore_index=True).to_parquet(
        folder / "decision_inputs.parquet", index=False
    )
    write(folder / "data_coverage.json", m.panel.metadata)


def paired(
    m: Market,
    folder: Path,
    names: tuple[str, ...],
    full: bool,
    root: Path,
    progress: Callable[[str], None],
) -> dict[str, Any]:
    dates = pd.DatetimeIndex(m.panel.days[m.first : m.last])
    prices = m.panel.spy[m.first - 1 : m.last]
    daily = {"SPTR": m.benchmark[1:] / m.benchmark[:-1] - 1, "SPY": prices[1:] / prices[:-1] - 1}
    ff = factors(root / "supplement", dates)
    progress("Decision dates, coverage and original filings")
    coverage(m, folder)
    rows = []
    details = {}
    for name in names:
        store = folder / name
        info = json.loads((store / "cases.json").read_bytes())
        details[name] = info
        series = pd.read_parquet(store / "paths.parquet")
        if not series.index.equals(dates):
            raise ValueError("Misaligned trial")
        daily[name] = series.base.to_numpy(float)
        for label, case in info["cases"].items():
            rows.append(
                dict(
                    strategy=name,
                    scenario=label,
                    **{k: v for k, v in case.items() if not isinstance(v, (dict, list))},
                    excluded=" ".join(case.get("exclude", [])),
                )
            )
    frame = pd.DataFrame(daily, index=dates)
    progress("Paired 10000-draw synchronous inference")
    stats = analyze(frame, benchmark="SPTR", family_size=len(CANDIDATES) + len(CONTROLS))
    frame.to_csv(folder / "returns.csv.gz", index_label="date")
    pd.DataFrame(rows).to_csv(folder / "scenarios.csv", index=False)
    for section in ("windows", "annual", "rolling"):
        pd.DataFrame(stats[section]).to_csv(folder / (section + ".csv"), index=False)
    metrics = stats["metrics"]
    if stats["settings"]["complete_years"] == list(range(2015, 2026)):
        for item in metrics.values():
            item["cagr_full_calendar_years"] = float(np.expm1(np.log1p(item["total_return"]) / 11))
    stress = {}
    gates = {}
    fits = {}
    for name in names:
        info = details[name]
        cases = info["cases"]
        rec = metrics[name]
        for k in (
            "commission",
            "slippage",
            "turnover",
            "ending_nav",
            "unpriced_exits",
            "top",
            "max_positions",
            "peak_active_weight_including_drift",
            "spy_pnl",
            "stock_pnl",
            "unfilled",
            "forced_exits",
            "member_removals",
            "involuntary_exits",
        ):
            rec[k] = cases["base"][k]
        rec["cost_drag_cagr"] = cases["cost_0"]["cagr"] - rec["cagr"]
        rec["break_even"] = info["breakeven"]
        rec["excess_vs_spy"] = rec["cagr"] - metrics["SPY"]["cagr"]
        fits[name] = regression(daily[name], ff)
        if name == "SPY_BUY":
            continue
        stress[name] = {
            "excess_30bp": cases["cost_30"]["excess_cagr"],
            "excess_50bp": cases["cost_50"]["excess_cagr"],
            "without_top_stock": cases.get("drop_1", {}).get("excess_cagr"),
            "top_removed": cases.get("drop_1", {}).get("exclude"),
            "without_top_at_30bp": cases.get(
                "cost_30_drop_own", cases.get("cost_30_drop_1", {})
            ).get("excess_cagr"),
            "zero_recovery_cagr": cases.get("loss", cases["base"])["cagr"],
            "zero_recovery_excess": cases.get("loss", cases["base"])["excess_cagr"],
            "phases": [
                rec["excess_cagr"],
                cases["phase_7"]["excess_cagr"],
                cases["phase_14"]["excess_cagr"],
            ],
        }
        gates[name] = assess(
            stats,
            name,
            stress=stress[name],
            evidence={
                "benchmark_status": OFFICIAL,
                "unpriced_exits": rec["unpriced_exits"],
                "protocol_locked": PROTOCOL_ID
                == "b2f16ab51d7e99c59994a2221188571c8eb6ad4ac84a5d599a589c1c5c57f939",
                "selection_precommitted": name == "core_quality",
                "benchmark_alignment_verified": True,
                "cash_only_long": True,
                "family_complete": full,
                "path": f"inference.json#/metrics/{name}, {name}/cases.json, data_coverage.json, registry.json",
                "corporate_actions_verified": False,
                "identity_verified": False,
                "single_unlock": False,
            },
        )

    def order(n: str) -> tuple:
        r = metrics[n]
        ref = metrics["SPTR"]
        return (
            bool(r["unpriced_exits"]),
            r["volatility"] > 1.1 * ref["volatility"]
            or r["max_drawdown"] < ref["max_drawdown"] - 0.05,
            stress[n]["excess_30bp"] <= 0,
            -r["rolling_win_rate"],
            -r["win_rate"],
            r["turnover"],
            n,
        )

    candidates = [s for s in CANDIDATES if s in names]
    representative = min(candidates, key=order)
    write(folder / "factor_regression.json", fits)
    write(folder / "gates.json", gates)
    pd.DataFrame(
        [
            {"strategy": n, **{k: v for k, v in r.items() if not isinstance(v, (dict, list))}}
            for n, r in metrics.items()
        ]
    ).to_csv(folder / "summary.csv", index=False)
    write(folder / "inference.json", {"settings": stats["settings"], "metrics": metrics})
    write(
        folder / "registry.json",
        {
            "run_id": folder.name,
            "protocol": SPEC,
            "protocol_sha256": PROTOCOL_ID,
            "prospective_addendum": HOLDOUT,
            "prospective_sha256": HOLDOUT_ID,
            "signal_code_sha256": signal_digest(),
            "engine": fingerprint(),
            "data": m.panel.metadata,
            "family_evaluations_in_this_run": int(full),
            "sample_already_seen": True,
            "historical_view_count": None,
            "historical_view_limit": "Adaptive development, prior observations not fully enumerable",
            "executable_paths": len(names),
            "nontraded_controls": ["SPY"],
            "benchmark": "SPTR",
            "independent_views": 0,
            "trials": [
                {
                    "strategy": n,
                    "family": next(
                        (f for f, entries in SPEC["mechanisms"].items() if n in entries), "control"
                    ),
                    "status": gates.get(n, {}).get("status", "CONTROL"),
                    "reasons": gates.get(n, {}).get("reasons", []),
                    "cases": list(details[n]["cases"]),
                    "folds": details[n]["folds"],
                }
                for n in names
            ],
        },
    )
    if full:
        progress("Rank IC, coverage and turnover by decision date")
        labels = diagnostics(m.panel, m.book, list(range(m.first - 2, m.last - 1, 21)))
        labels.to_csv(folder / "signals.csv", index=False)
        labels.groupby(["feature", "horizon"]).agg(
            n_dates=("date", "size"),
            ic=("ic", "mean"),
            coverage=("covered", "mean"),
            spread=("spread", "mean"),
            monotone=("monotone", "mean"),
            turnover=("top_replaced", "mean"),
            q1=("q1", "mean"),
            q2=("q2", "mean"),
            q3=("q3", "mean"),
            q4=("q4", "mean"),
            q5=("q5", "mean"),
        ).to_csv(folder / "predictability.csv")
        # Deduplicated continuous outer years; prior returns determine inherited holdings.
        outer = frame.loc["2019":"2025"]
        outer.to_csv(folder / "outer_daily.csv.gz", index_label="date")
        outer_result = analyze(outer, benchmark="SPTR", detail=False)
        write(folder / "outer.json", {"sample": "SEEN_DEVELOPMENT", **outer_result})
    primary = gates["core_quality"]
    write(
        folder / "scorecard.json",
        {
            "protocol": PROTOCOL_ID,
            "development": {
                "sample": "SEEN_DEVELOPMENT",
                "period": primary["period"],
                "strategy": primary["strategy"],
                "status": primary["status"],
                "gates": primary["gates"],
            },
            "independent": {
                "sample": "UNOBSERVED",
                "period": [HOLDOUT["from"], HOLDOUT["through"]],
                "strategy": HOLDOUT["candidate"],
                "status": "NOT_VERIFIED",
                "gates": {
                    key: {
                        **gate,
                        "value": None,
                        "passed": None,
                        "reason": "NOT_VERIFIED",
                        "evidence": None,
                        "period": HOLDOUT["from"] + "/" + HOLDOUT["through"],
                    }
                    for key, gate in primary["gates"].items()
                },
            },
            "unlock": HOLDOUT,
            "superseded_calendar": SPEC["lock"],
            "FORWARD": "NOT_STARTED",
            "live_trading_authorized": False,
            "alpha": "NO_DEMONSTRATED_ALPHA",
        },
    )
    return {
        "run_id": folder.name,
        "status": "READY",
        "report_schema": 1,
        "acceptance": "HISTORICAL_RECONSTRUCTED",
        "cutoff": str(m.panel.date_at(m.last - 1)),
        "data": m.panel.metadata,
        "benchmark": "SPTR",
        "primary": "core_quality",
        "representative": representative,
        "full": full,
        "highest_cagr_descriptive": max(candidates, key=lambda n: metrics[n]["cagr"]),
        "metrics": metrics,
        "stress": stress,
        "settings": stats["settings"],
        "annual": stats["annual"],
        "protocol": PROTOCOL_ID,
        "code": fingerprint(),
        "STRATEGY": {n: g["status"] for n, g in gates.items()},
        "independent": "NOT_VERIFIED",
        "FORWARD": "NOT_STARTED",
        "alpha": "NO_DEMONSTRATED_ALPHA",
        "broker_enabled": False,
    }
