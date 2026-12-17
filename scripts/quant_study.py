"""Offline research only. See docs/reference/quant-study.md for sources and limitations."""

import argparse
import csv
import hashlib
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from alphamosaic.backtesting.models import ReplayConfig
from alphamosaic.backtesting.tilts import diversified_weights, multi_factor_weights
from alphamosaic.evaluation.analytics import returns_metrics
from alphamosaic.evaluation.consistency import paired_consistency
from scripts.quant_challengers import PRICE_TESTS, TRACK_TESTS, exploratory
from scripts.quant_panels import INPUTS, panels

CASES = ("multi_factor", "equal_weight", "buy_and_hold", "diversified_tilt")


def targets(name: str, history: np.ndarray, symbols: list[str]) -> np.ndarray:
    if name in PRICE_TESTS or name in TRACK_TESTS:
        return exploratory(name, history)
    if name == "style_mix":
        if len(symbols) != 6 or not all(
            s.startswith("SMALL Hi" if i % 2 == 0 else "BIG Hi") for i, s in enumerate(symbols)
        ):
            raise ValueError("expected three small/big high group pairs")
        return np.tile([0.2 / 3, 0.8 / 3], 3)
    config = ReplayConfig()
    if name in ("buy_and_hold", "equal_weight"):
        return np.full(len(symbols), 1 / len(symbols))
    fn = {"multi_factor": multi_factor_weights, "diversified_tilt": diversified_weights}[name]
    result = fn({s: history[:, i].tolist() for i, s in enumerate(symbols)}, config)
    return np.asarray([result.get(s, 0.0) for s in symbols])


def simulate(
    daily: np.ndarray,
    symbols: list[str],
    first: int,
    name: str,
    cost_bp: int,
) -> tuple[np.ndarray, float]:
    """Continuous NAV, fractional positions. Only changes in holdings incur one-way cost."""
    length = 126 if name in PRICE_TESTS or name in TRACK_TESTS else 64
    if (
        daily.ndim != 2
        or daily.shape[1] != len(symbols)
        or len(set(symbols)) != len(symbols)
        or not symbols
        or first < length + 1
        or first >= len(daily)
        or not 0 <= cost_bp <= 1000
        or not np.isfinite(daily).all()
        or (daily <= -1).any()
    ):
        raise ValueError("invalid research return panel or cost")
    levels = np.cumprod(1.0 + daily, axis=0)
    weights = np.zeros(len(symbols))
    net = np.empty(len(daily) - first)
    turnover = 0.0
    for offset, row in enumerate(daily[first:]):
        factor = 1.0
        if offset == 0 or (offset % 21 == 0 and name != "buy_and_hold"):
            # A return ending at i is earned after entry at i-1 close.
            # Thus the latest signal input is strictly i-2, even at inception.
            end = first + offset - 1
            new = targets(name, levels[end - length : end], symbols)
            if (new < 0).any() or new.sum() > 1 + 1e-12 or not np.isfinite(new).all():
                raise ValueError("invalid long-only allocation")
            # Targets are percentages of wealth AFTER transaction costs.
            traded = 0.0
            for _ in range(16):
                traded = float(np.abs(new * factor - weights).sum())
                factor = 1.0 - cost_bp / 10000 * traded
            if abs(traded - np.abs(new * factor - weights).sum()) > 1e-12:
                raise ValueError("post-cost target did not converge")
            turnover += traded
            weights = new
        gross = 1.0 + float(weights @ row)
        net[offset] = factor * gross - 1.0
        weights = weights * (1.0 + row) / gross
    return net, turnover


def windows(returns: np.ndarray) -> list[float]:
    n = len(returns) // 63
    return (np.prod(1 + returns[: n * 63].reshape(-1, 63), axis=1) - 1).tolist()


def study(data: pd.DataFrame, start: int, end: int, *, high_groups: bool = False) -> dict[str, Any]:
    panel = data.loc[: str(end)]
    first = int(panel.index.searchsorted(pd.Timestamp(f"{start}-01-01")))
    raw = panel.to_numpy(dtype=float)
    ref = raw[first:, 0]
    if not np.isfinite(ref).all() or (ref <= -1).any():
        raise ValueError("invalid benchmark")
    reference = windows(ref)
    if not reference:
        raise ValueError("at least one complete window required")
    dates = panel.index[first:]
    result: dict[str, Any] = {
        "benchmark": str(panel.columns[0]),
        "dates": [str(dates[0].date()), str(dates[-1].date())],
        "sessions": len(dates),
        "unscored_trailing_sessions": len(dates) % 63,
        "last_scored_date": str(dates[len(reference) * 63 - 1].date()),
        "market": returns_metrics(ref),
        "assets": list(panel.columns[1:]),
        "market_windows": reference,
        "cases": {},
        "exploratory": {},
    }
    for cost in (15, 30):
        for name in (*CASES, "style_mix") if high_groups else CASES:
            net, turnover = simulate(raw[:, 1:], list(panel.columns[1:]), first, name, cost)
            if name == "style_mix":
                for drag in (0.01, 0.02):
                    adjusted = (1 + net) * (1 - drag) ** (1 / 252) - 1
                    result["cases"][f"{name}_{cost}_drag{int(100 * drag)}"] = {
                        "metrics": returns_metrics(adjusted),
                        "consistency": paired_consistency(windows(adjusted), reference, 63),
                    }
            folds = windows(net)
            excess = np.asarray(folds) - reference
            result["cases"][f"{name}_{cost}"] = {
                "metrics": returns_metrics(net),
                "turnover": turnover,
                "consistency": paired_consistency(folds, reference, 63),
                "windows": folds,
                "by_market": {
                    label: {
                        "count": int(mask.sum()),
                        "wins": int((excess[mask] > 0).sum()),
                        "mean_excess": float(excess[mask].mean()) if mask.any() else None,
                    }
                    for label, mask in [
                        ("positive", np.asarray(reference) > 0),
                        ("nonpositive", np.asarray(reference) <= 0),
                    ]
                },
            }
    if not high_groups and panel.columns[0] in {"SPY", "US_market"}:
        for name in (*PRICE_TESTS, *TRACK_TESTS):
            base = 0 if name in TRACK_TESTS else 1
            net, turnover = simulate(raw[:, base:], list(panel.columns[base:]), first, name, 15)
            result["exploratory"][name] = {
                "metrics": returns_metrics(net),
                "turnover": turnover,
                "consistency": paired_consistency(windows(net), reference, 63),
            }
    return result


def write_summary(output: dict[str, Any], path: Path) -> None:
    """Aggregate diagnostics only. Omit daily levels and window paths."""
    with path.open("x", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(
            [
                "panel",
                "period",
                "benchmark",
                "analysis",
                "case",
                "cagr",
                "market_cagr",
                "max_drawdown",
                "market_max_drawdown",
                "wins",
                "windows",
                "mean_excess",
                "worst_excess",
                "ci_low",
                "ci_high",
                "status",
            ]
        )
        for panel, periods in output["panels"].items():
            for period, report in periods.items():
                ref = report["market"]
                for group in ("cases", "exploratory"):
                    for name, row in report[group].items():
                        metrics = row["metrics"]
                        paired = row["consistency"]
                        bounds = paired["mean_excess_block_ci95"] or [None, None]
                        writer.writerow(
                            [
                                panel,
                                period,
                                report["benchmark"],
                                group,
                                name,
                                *[
                                    round(x, 8) if isinstance(x, float) else x
                                    for x in (
                                        metrics["cagr"],
                                        ref["cagr"],
                                        metrics["max_drawdown"],
                                        ref["max_drawdown"],
                                        paired["wins"],
                                        paired["windows"],
                                        paired["mean_excess"],
                                        paired["worst_excess"],
                                        *bounds,
                                        paired["status"],
                                    )
                                ],
                            ]
                        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path)
    args = parser.parse_args()
    root: Path = args.sources
    # Check frozen files before parsing provider-specific CSV and XLSX layouts.
    manifest = json.loads(Path(__file__).with_name("quant_inputs.json").read_text(encoding="utf-8"))
    cutoff = datetime.now(UTC)
    for name in INPUTS:
        item = manifest[name]
        if datetime.fromisoformat(item["retrieved_at"]) > cutoff:
            raise ValueError("source is after cutoff")
        if hashlib.sha256((root / name).read_bytes()).hexdigest() != item["sha256"]:
            raise ValueError(f"changed {name}: review new vintage separately")
    output: dict[str, Any] = {
        "cutoff": cutoff.isoformat(),
        "quality": "HISTORICAL",
        "mode": "RECONSTRUCTED_NAV_DIAGNOSTIC",
        "alpha_status": "NO_DEMONSTRATED_ALPHA",
        "broker_enabled": False,
        "annualization_sessions": 252,
        "signal_lag_closes": 1,
        "rebalance_sessions": 21,
        "cost_unit": "BPS_ONE_WAY",
        "limitations": [
            "Historical revisions, fixed US ETF universe, no point-in-time certification.",
            "Fractional NAV model. No execution or inner turnover model for academic portfolios.",
            "Panels overlap. Exploratory variants were designed after inspecting US results.",
            "Intervals are descriptive, not adjusted for multiple trials.",
        ],
        "sources": {k: {**v, "url": INPUTS[k]} for k, v in manifest.items()},
        "panels": {},
    }
    for name, data in panels(root):
        spans = [(2005, 2014)] if name == "spdr" else [(1965, 1999), (2000, 2014)]
        periods = (
            [(1992, 2025)] if "/" in name and not name.startswith("US/") else [*spans, (2015, 2025)]
        )
        if name == "style_funds":
            periods = [(2015, 2025)]
        output["panels"][name] = {
            f"{start}-{end}": study(data, start, end, high_groups=name.endswith("/high_groups"))
            for start, end in periods
        }
    folder = Path("runtime") / "quant-studies" / uuid.uuid4().hex
    folder.mkdir(parents=True, exist_ok=False)
    path = folder / "panels.json"
    path.write_text(json.dumps(output, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    write_summary(output, folder / "summary.csv")
    print(path)


if __name__ == "__main__":
    main()
