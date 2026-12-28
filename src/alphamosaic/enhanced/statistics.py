"""Paired daily path diagnostics. All returns, drawdowns and costs are fractions.

This module never selects a strategy. Descriptive intervals and the centered
family test answer different questions. Neither certifies a data source.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from functools import lru_cache
from math import ceil, isfinite, sqrt
from typing import Any

import exchange_calendars as xcals
import numpy as np
import pandas as pd

from alphamosaic.enhanced.reference import HOLDOUT

YEAR = 252
WINDOW = 63
BLOCKS = (2, 4, 6)
OFFICIAL = "SP500_TOTAL_RETURN_USD"
_EPS = 1e-14
Record = dict[str, Any]


@lru_cache(maxsize=8)
def _calendar(start: int, end: int) -> pd.DatetimeIndex:
    return xcals.get_calendar("XNYS", start=f"{start}-01-01", end=f"{end}-12-31").sessions


def _validated(frame: pd.DataFrame, benchmark: str) -> tuple[pd.DatetimeIndex, np.ndarray]:
    if len(frame) < 2 or benchmark not in frame.columns or len(frame.columns) < 2:
        raise ValueError("two or more paired daily observations and a benchmark required")
    if frame.columns.has_duplicates or not all(
        isinstance(x, str) and x and x.strip() == x for x in frame.columns
    ):
        raise ValueError("distinct nonempty strategy IDs required")
    if isinstance(frame.index, pd.MultiIndex) or pd.api.types.is_numeric_dtype(frame.index):
        raise ValueError("expected dated session index")
    dates = pd.DatetimeIndex(frame.index)
    if dates.tz is not None:
        dates = dates.tz_localize(None)
    if (
        dates.hasnans
        or dates.has_duplicates
        or not dates.is_monotonic_increasing
        or not dates.equals(pd.DatetimeIndex(dates.strftime("%Y-%m-%d")))
    ):
        raise ValueError("session dates must be unique, increasing and normalized")
    if any(dtype.kind not in "iuf" for dtype in frame.dtypes):
        raise ValueError("returns must be numeric")
    daily = frame.to_numpy(dtype=np.float64)
    if not np.isfinite(daily).all() or np.any(daily <= -1):
        raise ValueError("finite paired daily returns with positive wealth required")
    return dates, daily


def _gross(log_sum: np.ndarray) -> np.ndarray:
    with np.errstate(over="raise", invalid="raise"):
        try:
            return np.expm1(log_sum)
        except FloatingPointError as exc:
            raise ValueError("compounded returns exceed numeric range") from exc


def _circular_means(
    rng: np.random.Generator, values: np.ndarray, block: int, draws: int
) -> np.ndarray:
    """Wrap, concatenate and truncate. Each draw shares starts across ALL columns."""
    size = len(values)
    starts = rng.integers(size, size=(draws, ceil(size / block)))
    # Prefix sums avoid materializing draws × sessions × instruments.
    prefix = np.vstack((np.zeros(values.shape[1]), np.cumsum(np.vstack((values, values)), axis=0)))
    sampled = np.zeros((draws, values.shape[1]))
    for i, offset in enumerate(starts.T):
        width = min(block, size - block * i)
        sampled += prefix[offset + width] - prefix[offset]
    return sampled / size


def _inference(
    logs: np.ndarray, windows: np.ndarray, market: int, seed: int, draws: int, family: int
) -> list[Record]:
    results: list[Record] = [{} for _ in range(logs.shape[1])]
    # Inadequate samples get descriptive point estimates, not artificial null tests.
    if len(windows) < 20:
        return results
    active = np.arange(logs.shape[1]) != market
    differences = windows[:, active] - windows[:, [market]]
    observed = differences.mean(axis=0)
    for block in BLOCKS:
        rng = np.random.default_rng([seed, block])
        means = _circular_means(rng, differences, block, draws)
        ci = np.percentile(means, [2.5, 97.5], axis=0)
        # The centered null is equivalent to resampling centered differences.
        null = means - observed
        maxima = null.max(axis=1, keepdims=True)
        raw = (1 + (null >= observed - _EPS).sum(axis=0)) / (draws + 1)
        adjusted = (1 + (maxima >= observed - _EPS).sum(axis=0)) / (draws + 1)
        # If the registry contains extra pruned branches, unknown dependence
        # prevents representing those branches in the sampled joint maximum.
        if family > differences.shape[1]:
            adjusted = np.maximum(adjusted, np.minimum(1.0, family * raw))
        # A separate paired, daily circular draw includes the remainder. Holding
        # the terminal partial quarter fixed would understate its uncertainty.
        annual = _gross(_circular_means(rng, logs, block * WINDOW, draws) * YEAR)
        cagr_ci = np.percentile(annual[:, active] - annual[:, [market]], [2.5, 97.5], axis=0)
        for j, column in enumerate(np.flatnonzero(active)):
            results[column][str(block)] = {
                "ci95": ci[:, j].tolist(),
                "p_raw": float(raw[j]),
                "p_adjusted": float(adjusted[j]),
                "cagr_ci95": cagr_ci[:, j].tolist(),
                "windows_per_block": block,
                "full_blocks": len(windows) // block,
            }
    return results


def _underwater(log_nav: np.ndarray) -> tuple[float, int, int]:
    underwater = log_nav - np.maximum.accumulate(log_nav)
    recovered = np.flatnonzero(underwater >= -_EPS)
    durations = np.diff(np.append(recovered, len(log_nav))) - 1
    return float(np.expm1(underwater.min())), int(durations.max()), int(durations[-1])


def _risk(daily: np.ndarray, benchmark: np.ndarray) -> Record:
    diff = daily - benchmark
    te = float(diff.std(ddof=1)) * sqrt(YEAR)
    vol = float(daily.std(ddof=1)) * sqrt(YEAR)
    ref_vol = float(benchmark.std(ddof=1)) * sqrt(YEAR)
    beta = None
    if ref_vol > _EPS:
        beta = float(np.cov(daily, benchmark, ddof=1)[0, 1] * YEAR / ref_vol**2)

    def capture(mask: np.ndarray) -> float | None:
        return float(daily[mask].mean() / benchmark[mask].mean()) if mask.any() else None

    # Diagnostic based on realised vol, never an ex-ante investable return.
    # Scale down only. No lending income, financing or leverage assumptions.
    matched = None
    if min(vol, ref_vol) > _EPS:
        risk = min(vol, ref_vol)
        candidate = np.log1p(daily * (risk / vol))
        comparator = np.log1p(benchmark * (risk / ref_vol))
        cagr = _gross(np.array([candidate.mean(), comparator.mean()]) * YEAR)
        matched = {
            "annualized_volatility": risk,
            "strategy_weight": risk / vol,
            "benchmark_weight": risk / ref_vol,
            "strategy_cagr": float(cagr[0]),
            "benchmark_cagr": float(cagr[1]),
            "excess_cagr": float(cagr[0] - cagr[1]),
        }
    return {
        "volatility": vol,
        "tracking_error": te,
        "information_ratio": float(diff.mean() * YEAR / te) if te > _EPS else None,
        "beta": beta,
        "up_capture": capture(benchmark > 0),
        "down_capture": capture(benchmark < 0),
        "risk_matched_diagnostic": matched,
    }


def _records(
    names: list[str],
    labels: list[str],
    bounds: list[tuple[int, int]],
    values: np.ndarray,
    market: int,
) -> list[Record]:
    return [
        {
            "strategy": name,
            "start": labels[first],
            "end": labels[stop - 1],
            "sessions": stop - first,
            "return": float(values[k, j]),
            "benchmark_return": float(values[k, market]),
            "excess": float(values[k, j] - values[k, market]),
        }
        for k, (first, stop) in enumerate(bounds)
        for j, name in enumerate(names)
    ]


def analyze(
    returns: pd.DataFrame,
    *,
    benchmark: str = "SPY",
    seed: int = 20261227,
    draws: int = 10_000,
    family_size: int | None = None,
    detail: bool = True,
) -> Record:
    """Evaluate continuous daily net paths. Do not include an opening NAV row.

    Supply every investigated candidate in the same matrix, including failures.
    A larger registered family size additionally charges omitted branches.
    """
    dates, daily = _validated(returns, benchmark)
    names = list(returns.columns)
    market = names.index(benchmark)
    family = len(names) - 1 if family_size is None else family_size
    if type(family) is not int or family < len(names) - 1:
        raise ValueError("family must cover every non-benchmark column")
    if type(draws) is not int or draws < 10_000 or type(seed) is not int or seed < 0:
        raise ValueError("use a nonnegative integer seed and at least 10000 draws")
    labels = dates.strftime("%Y-%m-%d").tolist()
    year = np.array(dates.strftime("%Y"), dtype=int)
    calendar = _calendar(int(year[0]), int(year[-1]))
    expected = calendar[(calendar >= dates[0]) & (calendar <= dates[-1])]
    calendar_year = np.array(calendar.strftime("%Y"), dtype=int)
    complete = [
        int(y) for y in np.unique(year) if dates[year == y].equals(calendar[calendar_year == y])
    ]
    n = len(daily)
    logs = np.log1p(daily)
    log_nav = np.vstack((np.zeros(len(names)), np.cumsum(logs, axis=0)))
    total = _gross(log_nav[-1])
    annualized = _gross(log_nav[-1] * (YEAR / n))
    quarters = np.arange(0, n + 1, WINDOW)
    windows = _gross(np.diff(log_nav[quarters], axis=0))
    full = _gross(log_nav[quarters[-1]])
    boundaries = np.r_[0, np.flatnonzero(np.diff(year)) + 1, n]
    annual = _gross(np.diff(log_nav[boundaries], axis=0))
    rolling = _gross(log_nav[YEAR:] - log_nav[:-YEAR])
    boot = _inference(logs, windows, market, seed, draws, family)
    measures: dict[str, Record] = {}
    for j, name in enumerate(names):
        gap = windows[:, j] - windows[:, market]
        wins = int((gap > _EPS).sum())
        dd, duration, _ = _underwater(log_nav[:, j])
        relative_dd, lag, ongoing = _underwater(log_nav[:, j] - log_nav[:, market])
        annual_gap = annual[:, j] - annual[:, market]
        best = int(year[boundaries[annual_gap.argmax()]])
        kept = year != best
        residual = None
        if kept.any():
            outside = _gross(logs[kept][:, [j, market]].mean(axis=0) * YEAR)
            residual = float(outside[0] - outside[1])
        main = boot[j].get("4", {})
        rolling_gap = rolling[:, j] - rolling[:, market]
        measures[name] = {
            "cagr": float(annualized[j]),
            "total_return": float(total[j]),
            "excess_cagr": float(annualized[j] - annualized[market]),
            "max_drawdown": dd,
            "max_drawdown_sessions": duration,
            "relative_max_drawdown": relative_dd,
            "longest_underperformance_sessions": lag,
            "ongoing_underperformance_sessions": ongoing,
            "annual_wins": int((annual_gap > _EPS).sum()),
            "best_active_year": best,
            "without_best_year": residual,
            "rolling_win_rate": float((rolling_gap > _EPS).mean()) if len(rolling) else None,
            "rolling_worst_excess": float(rolling_gap.min()) if len(rolling) else None,
            "wins": wins,
            "windows": len(gap),
            "win_rate": wins / len(gap) if len(gap) else None,
            "mean_window_excess": float(gap.mean()) if len(gap) else None,
            "full_window_excess": float(full[j] - full[market]) if len(gap) else None,
            "worst_window_excess": float(gap.min()) if len(gap) else None,
            "up_windows": int((windows[:, market] > 0).sum()),
            "down_windows": int((windows[:, market] < 0).sum()),
            "ci95": main.get("ci95"),
            "p_adjusted": main.get("p_adjusted"),
            "cagr_ci95": main.get("cagr_ci95"),
            "bootstrap": boot[j],
            **_risk(daily[:, j], daily[:, market]),
        }
    settings = {
        "start": labels[0],
        "end": labels[-1],
        "sessions": n,
        "complete_years": complete,
        "calendar": "XNYS",
        "calendar_aligned": dates.equals(expected),
        "annualization": YEAR,
        "window_sessions": WINDOW,
        "tail_sessions": n % WINDOW,
        "benchmark": benchmark,
        "draws": draws,
        "seed": seed,
        "blocks": list(BLOCKS),
        "primary_block": 4,
        "family_size": family,
        "tested": len(names) - 1,
        "family": [name for name in names if name != benchmark],
        "family_test": "centered_max_mean" + ("_and_bonferroni" if family >= len(names) else ""),
        "mean_interval": "paired_uncentered_complete_circular_window_blocks",
        "cagr_interval": "paired_circular_daily_log_return_blocks_including_tail",
        "inference": "ESTIMATED" if len(windows) >= 20 else "INSUFFICIENT_WINDOWS",
    }
    result = {"settings": settings, "metrics": measures}
    if detail:
        annual_bounds = list(zip(boundaries[:-1].tolist(), boundaries[1:].tolist(), strict=True))
        quarterly_bounds = [(i * WINDOW, (i + 1) * WINDOW) for i in range(len(windows))]
        rolling_bounds = [(i, i + YEAR) for i in range(len(rolling))]
        result.update(
            annual=_records(names, labels, annual_bounds, annual, market),
            rolling=_records(names, labels, rolling_bounds, rolling, market),
            windows=_records(names, labels, quarterly_bounds, windows, market),
        )
    return result


def _number(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value):
        return float(value)
    return None


def _mature_holdout(config: Record, windows: int) -> bool:
    """Apply the dated F1 amendment without changing A1 performance thresholds."""
    start = date.fromisoformat(HOLDOUT["from"])
    end = date.fromisoformat(HOLDOUT["through"])
    now = datetime.now(UTC)
    if now.date() <= end or now < datetime.fromisoformat(HOLDOUT["earliest_review_utc"]):
        return False
    years = list(range(start.year, end.year + 1))
    if config["complete_years"] != years or config["calendar_aligned"] is not True:
        return False
    # Expected sessions may change when future special closures become known.
    # Use the calendar in force at review, never a projected session count.
    sessions = _calendar(start.year, end.year)
    labels = sessions.strftime("%Y-%m-%d").tolist()
    return (
        config["calendar"] == HOLDOUT["calendar"]
        and config["start"] == labels[0]
        and config["end"] == labels[-1]
        and config["sessions"] == len(sessions)
        and config["window_sessions"] == WINDOW == HOLDOUT["window"]
        and windows == len(sessions) // WINDOW
        and config["tail_sessions"] == len(sessions) % WINDOW
    )


def assess(
    result: Record,
    candidate: str,
    *,
    stress: Record | None = None,
    evidence: Record | None = None,
) -> Record:
    """Apply the same hurdles to development and locked samples, failing closed.

    Product runs default to reconstructed history. Confirmation also needs an
    independent, prospective evidence review. A boolean on its own is never
    enough to turn a historical run, price index or proxy into confirmation.
    """
    stress = stress or {}
    evidence = evidence or {}
    config = result["settings"]
    benchmark = config["benchmark"]
    if candidate == benchmark or candidate in ("SPY", "SPY_BUY", "SPTR"):
        raise ValueError("a benchmark cannot be promoted")
    paths = result["metrics"]
    base, ref, spy = paths[candidate], paths[benchmark], paths.get("SPY", {})
    data = evidence.get("data", "HISTORICAL_RECONSTRUCTED")
    period = f"{config['start']}/{config['end']}"
    execution = evidence.get("execution", "NEXT_CLOSE_RECONSTRUCTED")
    official = benchmark == "SPTR" and evidence.get("benchmark_status") == OFFICIAL
    sample = evidence.get("sample", "SEEN_DEVELOPMENT")
    source = str(evidence.get("path", f"metrics/{candidate}"))
    gates: dict[str, Record] = {}

    def add(key: str, value: Any, rule: str, passed: bool, group: str = "performance") -> None:
        if value is None:
            passed = False
        gates[key] = {
            "value": value,
            "requirement": rule,
            "passed": bool(passed),
            "group": group,
            "evidence": source,
            "period": period,
            "reason": None if passed else ("MISSING" if value is None else "NOT_MET"),
        }

    def minimum(
        key: str, value: Any, bound: float, *, strict: bool = False, group: str = "performance"
    ) -> None:
        parsed = _number(value)
        passed = parsed is not None and (parsed > bound if strict else parsed >= bound)
        add(key, parsed, f"{'>' if strict else '>='} {bound}", passed, group)

    add("official_index", benchmark, OFFICIAL, official, "data")
    add("source", data, "POINT_IN_TIME_VERIFIED", data == "POINT_IN_TIME_VERIFIED", "data")
    add("execution", execution, "NEXT_OPEN_VERIFIED", execution == "NEXT_OPEN_VERIFIED", "data")
    exits = _number(evidence.get("unpriced_exits"))
    add("unpriced_exits", exits, "= 0", exits == 0, "data")
    for label in (
        "corporate_actions_verified",
        "identity_verified",
        "ledger_verified",
        "benchmark_alignment_verified",
        "cash_only_long",
        "protocol_locked",
        "family_complete",
        "selection_precommitted",
        "single_unlock",
    ):
        value = evidence.get(label)
        add(
            label,
            value,
            "verified",
            value is True,
            "data"
            if label
            in (
                "corporate_actions_verified",
                "identity_verified",
                "ledger_verified",
                "benchmark_alignment_verified",
                "cash_only_long",
            )
            else "qualification",
        )
    add(
        "calendar",
        config["calendar_aligned"],
        "uninterrupted XNYS sessions",
        config["calendar_aligned"] is True,
        "data",
    )
    prospective = sample == "INDEPENDENT_LOCKED" and _mature_holdout(config, base["windows"])
    add(
        "sample",
        sample,
        f"INDEPENDENT_LOCKED {HOLDOUT['id']} {HOLDOUT['from']}/{HOLDOUT['through']} "
        f"on or after {HOLDOUT['earliest_review_utc']}",
        prospective,
        "qualification",
    )
    primary = HOLDOUT["candidate"]
    add("locked_rule", candidate, primary, candidate == primary, "qualification")
    add("seed", config["seed"], "20261227", config["seed"] == 20261227, "qualification")
    minimum("registered_family", config["family_size"], 42, group="qualification")
    minimum("complete_years", len(config["complete_years"]), 5, group="qualification")
    minimum("windows", base["windows"], 20, group="qualification")
    minimum("draws", config["draws"], 10_000, group="qualification")
    minimum("excess_cagr", base["excess_cagr"], 0.03)
    minimum("terminal_lead", base["total_return"] - ref["total_return"], 0, strict=True)
    delta_spy = base["cagr"] - spy["cagr"] if "cagr" in spy else None
    minimum("excess_vs_spy", delta_spy, 0, strict=True)
    minimum("information_ratio", base["information_ratio"], 0.50)
    penalty = abs(base["max_drawdown"]) - abs(ref["max_drawdown"])
    add("drawdown_penalty", penalty, "<= 0.05", penalty <= 0.05)
    ratio = base["volatility"] / ref["volatility"] if ref["volatility"] > _EPS else None
    add("volatility_ratio", ratio, "<= 1.10", ratio is not None and ratio <= 1.10)
    minimum("win_rate", base["win_rate"], 0.75)
    minimum("mean_window_excess", base["mean_window_excess"], 0.005)
    minimum("full_window_excess", base["full_window_excess"], 0, strict=True)
    minimum("ci95_lower", base["ci95"][0] if base["ci95"] else None, 0, strict=True)
    p = _number(base["p_adjusted"])
    add("p_adjusted", p, "< 0.05", p is not None and 0 <= p < 0.05)
    minimum("excess_30bp", stress.get("excess_30bp"), 0, strict=True)
    bp50 = _number(stress.get("excess_50bp"))
    add("excess_50bp", bp50, "report regardless of sign", bp50 is not None)
    # Prefer the observed paths to a caller's incompatible year deletion.
    minimum("without_best_year", base["without_best_year"], 0, strict=True)
    minimum("without_top_stock", stress.get("without_top_stock"), 0, strict=True)
    shifts = stress.get("phases")
    if isinstance(shifts, dict):
        shifts = [shifts.get(str(i), shifts.get(i)) for i in (0, 7, 14)]
    phases = [_number(x) for x in shifts] if isinstance(shifts, (list, tuple)) else []
    valid = len(phases) == 3 and all(x is not None for x in phases)
    valid = valid and phases[0] is not None and abs(phases[0] - base["excess_cagr"]) <= 1e-9
    add(
        "phases",
        phases or None,
        ">= 2 positive among 0,7,14 with aligned base",
        valid and sum(x is not None and x > 0 for x in phases) >= 2,
    )
    reasons = [key for key, gate in gates.items() if not gate["passed"]]
    missed = [
        k for k in reasons if gates[k]["group"] == "performance" and gates[k]["value"] is not None
    ]
    if missed:
        status = "BELOW_TARGET"
    elif not reasons:
        status = "CONFIRMED_IN_LOCKED_SAMPLE"
    elif base["windows"] < 20 or any(gates[k]["group"] == "performance" for k in reasons):
        status = "INSUFFICIENT_EVIDENCE"
    else:
        status = "EXPLORATORY_ONLY"
    return {
        "strategy": candidate,
        "status": status,
        "gates": gates,
        "reasons": reasons,
        "alpha": "NO_DEMONSTRATED_ALPHA" if reasons else f"CONFIRMED_IN_LOCKED_SAMPLE {period}",
        "challenge_target": base["excess_cagr"] >= 0.05,
        "data": data,
        "sample": sample,
        "period": period,
        "execution": execution,
        "benchmark_status": OFFICIAL if official else "PROXY_ONLY",
        "statistical_qualification": "INSUFFICIENT_EVIDENCE"
        if any(gates[k]["group"] != "performance" for k in reasons)
        else "QUALIFIED_SAMPLE",
        "live_trading_authorized": False,
    }


def engineering_status(checks: Record) -> Record:
    """Require an evidence pointer for every passed path, including optional hosts."""
    required = ("install", "offline", "archive", "network", "terminal", "codex", "other_hosts")
    rows: dict[str, Record] = {}
    for key in dict.fromkeys((*required, *checks)):
        raw = checks.get(key, {})
        state = raw.get("status", "NOT_RUN")
        if state == "PASS" and not raw.get("evidence"):
            state = "NOT_VERIFIED"
        rows[key] = {**raw, "status": state}
    missing = [name for name, row in rows.items() if row["status"] != "PASS"]
    failed = any(row["status"] == "FAIL" for row in rows.values())
    return {
        "status": "FAIL" if failed else "PARTIAL" if missing else "PASS",
        "checks": rows,
        "pending": missing,
    }


def forward_status(
    issued_at: datetime | None = None,
    due_at: datetime | None = None,
    verified_at: datetime | None = None,
    *,
    as_of: datetime | None = None,
) -> str:
    """Read-only observation state. A single record cannot certify a strategy."""
    now = as_of or datetime.now(UTC)
    if any(t is not None and t.utcoffset() is None for t in (issued_at, due_at, verified_at, now)):
        raise ValueError("forward evidence needs timezone-aware timestamps")
    if issued_at is None and due_at is None and verified_at is None:
        return "NOT_STARTED"
    if not issued_at or not due_at or due_at <= issued_at or issued_at > now:
        raise ValueError("invalid forward chronology")
    if verified_at is not None:
        if not (due_at <= verified_at <= now):
            raise ValueError("verification may not precede maturity or follow observation")
        return "VERIFIED"
    return "WAITING_FOR_MATURITY" if now < due_at else "MATURED_UNVERIFIED"
