"""Read-only replay of exported adjusted-close journals, with optional pinned source checks.

The verifier intentionally does not import the research loader, statistics
module, simulator or factor model. Source mode reads price data directly.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import math
import re
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import UTC, date, datetime
from math import fsum, isclose
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import exchange_calendars as xcals
import numpy as np
import pandas as pd

from alphamosaic.enhanced.verification import ReferenceMarks, verify_directory

PINS = {
    "wide/prices.parquet": "0e01cd5b16af4eb5cd3a86b9981440e0c347a1493eeded0f2951b0b288ef84ba",
    "wide/members.parquet": "49bffe3a6c370435bdcddd1272c9dd9a48a4fd60de85cdb2de07e26af89fb961",
    "wide/no_trade_days.csv": "e6ce9efaeea91b3e3e8198a6a3b20bf56d217e82fe83c83b133fab27492de2f1",
    "wide/exit_gaps.csv": "7fd978df63316793d0b9c7497ba13aa48789f71c02b2db919e884fb0f215364a",
    "supplement/sptr.json": "16ab9d94eb5ff3c77cc344a8d447c8f72c56bebbe62535a06036e8eec6e83ebd",
}
FACTS = "66e8131560256b839c12425752cdfcb9bea1c129c8510e811db10168a0e275bb"


def archive_marks(
    root: Path, start: str, end: str, *, historical_amounts: dict[str, np.ndarray] | None = None
) -> ReferenceMarks:
    """Match each close and order to a source record and its effective membership snapshot."""
    for name, expected in PINS.items():
        path = (root / name).resolve()
        if not path.is_relative_to(root.resolve()):
            raise ValueError("invalid archive root")
        with path.open("rb") as fh:
            if hashlib.file_digest(fh, "sha256").hexdigest() != expected:
                raise ValueError(f"independent checksum mismatch: {name}")
    sessions = xcals.get_calendar("XNYS").sessions_in_range(start, end)
    dates = tuple(sessions.strftime("%Y-%m-%d"))
    offsets = {d: i for i, d in enumerate(dates)}
    raw = json.loads((root / "supplement/sptr.json").read_bytes())["chart"]["result"][0]
    if raw["meta"]["symbol"] != "^SP500TR" or raw["meta"]["currency"] != "USD":
        raise ValueError("invalid total return instrument")
    by_day = {}
    ny = ZoneInfo("America/New_York")
    for timestamp, close in zip(
        raw["timestamp"], raw["indicators"]["quote"][0]["close"], strict=True
    ):
        day = datetime.fromtimestamp(timestamp, ny).date().isoformat()
        if day in by_day or not close or close <= 0:
            raise ValueError("duplicate or incomplete index")
        by_day[day] = close
    prices = (
        {"SPTR": np.array([by_day[day] for day in dates])} if historical_amounts is None else {}
    )
    trade: dict[str, np.ndarray] = {}
    rows = pd.read_parquet(
        root / "wide/prices.parquet",
        columns=["ticker", "date", "adj_close", "volume", "source", "close"],
        filters=[
            ("date", ">=", datetime.fromisoformat(start)),
            ("date", "<=", datetime.fromisoformat(end)),
        ],
    )
    for symbol, group in rows.groupby("ticker", observed=True):
        if group["date"].duplicated().any():
            raise ValueError("duplicate archived observations")
        where = sessions.get_indexer(group["date"])
        if (where < 0).any():
            raise ValueError("non-session observation")
        instrument = str(symbol)
        levels = np.full(len(dates), np.nan)
        levels[where] = group["adj_close"].to_numpy(float)
        prices[instrument] = levels
        if historical_amounts is not None:
            amounts = np.full(len(dates), np.nan)
            amounts[where] = (group["volume"] * group["close"]).to_numpy(float)
            historical_amounts[instrument] = amounts
        valid = np.zeros(len(dates), dtype=bool)
        valid[where] = (group["volume"].to_numpy(float) > 0) & ~group["source"].str.contains(
            "carried"
        ).to_numpy(bool)
        trade[instrument] = valid & np.isfinite(levels) & (levels > 0)
    with (root / "wide/no_trade_days.csv").open(encoding="utf8") as fh:
        for row in csv.DictReader(fh):
            if row["date"] in offsets and row["ticker"] in trade:
                trade[row["ticker"]][offsets[row["date"]]] = False
    with (root / "wide/exit_gaps.csv").open(encoding="utf8") as fh:
        for row in csv.DictReader(fh):
            if row["ticker"] in trade:
                for i, day in enumerate(dates):
                    if row["last_trade"] < day < row["next_trade"]:
                        trade[row["ticker"]][i] = False
    history: dict[str, frozenset[str]] = {}
    members = pd.read_parquet(root / "wide/members.parquet")
    for on, snapshot in members.groupby("date"):
        symbols = frozenset(snapshot["ticker"])
        if len(symbols) != len(snapshot):
            raise ValueError("duplicate snapshot member")
        history[str(on)[:10]] = symbols
    effective = sorted(history)
    if not effective or effective[0] > dates[0]:
        raise ValueError("missing membership snapshot")
    universe = tuple(history[effective[bisect_right(effective, d) - 1]] for d in dates)
    return ReferenceMarks(dates, prices, trade, universe)


def _class_id(symbol: str, day: str) -> str:
    if symbol == "RTX" and day < "2020-04-03":
        return "UTX"
    if symbol == "DD" and day < "2019-06-01":
        return "DWDP"
    return re.sub(r"-\d{6}$", "", symbol)


def _core_targets(
    feed: ReferenceMarks,
    amounts: dict[str, np.ndarray],
    facts: dict[str, Any],
    signal: int,
    previous: set[str],
) -> tuple[dict[str, float], int]:
    """Compute four midranks from raw price history and pinned normalized 10-Ks."""
    dates = feed.dates
    first, day = dates[signal - 125], dates[signal]
    identity = facts["links"]
    observed = sorted(k for k in identity if k < day)
    today = date.fromisoformat(day)
    if not observed or (today - date.fromisoformat(observed[-1])).days > 45:
        raise ValueError(f"{day}: no dated issuer mapping")
    links = identity[observed[-1]]
    known = [(k, max(first, dates[bisect_right(dates, k)])) for k in observed if k >= first]
    j = bisect_left(observed, first)
    if j and (date.fromisoformat(first) - date.fromisoformat(observed[j - 1])).days <= 45:
        known.append((observed[j - 1], first))
    companies: dict[int, list[str]] = defaultdict(list)
    members = frozenset.intersection(*feed.members[signal - 125 : signal + 1])
    for security in sorted(members):
        if not feed.tradable[security][signal - 125 : signal + 1].all():
            continue
        cik = links.get(_class_id(security, day))
        # 2019-03-20: DIS code retained by the successor registrant. The
        # date-only map lagged the event. Do not use its predecessor's filing.
        if security == "DIS" and cik != (1744489 if day >= "2019-03-20" else 1001039):
            continue
        if cik:
            companies[cik].append(security)
    rows = {}
    for cik, tickers in companies.items():
        choices = [
            r
            for r in facts["filings"].get(str(cik), [])
            if 0 < (today - date.fromisoformat(r["filed"])).days <= 460
            and 0 <= (today - date.fromisoformat(r["period"])).days <= 550
            and datetime.fromisoformat(r["accepted_at"])
            .astimezone(ZoneInfo("America/New_York"))
            .date()
            < today
        ]
        if not choices:
            continue
        last = max(r["period"] for r in choices)
        match = [r for r in choices if r["period"] == last]
        if len(match) != 1:
            continue
        median = {s: np.median(amounts[s][signal - 59 : signal + 1]) for s in tickers}
        complete = all(np.isfinite(value) and value > 0 for value in median.values())
        symbol = min(tickers, key=lambda s: (-median[s] if complete else 0, s))
        if any(identity[k].get(_class_id(symbol, effective), cik) != cik for k, effective in known):
            continue
        r = match[0]
        px = feed.prices[symbol]
        rows[symbol] = (
            r["income"] / r["assets"],
            (r["income"] - r["prior_income"]) / r["assets"],
            px[signal - 21] / px[signal - 125] - 1,
            -float(np.std(px[signal - 62 : signal + 1] / px[signal - 63 : signal] - 1, ddof=1)),
        )
    if not rows:
        raise ValueError(f"{day}: no rankable issuers")
    score = pd.DataFrame.from_dict(rows, orient="index").rank(method="average").sum(axis=1)
    ordered = sorted(rows, key=lambda s: (-score[s], s))
    retained = [s for s in ordered[:45] if s in previous]
    winners = (retained + [s for s in ordered if s not in retained])[:30]
    return {"SPY": 0.60, **dict.fromkeys(winners, 0.4 / 30)}, len(rows)


def audit_primary(archive: Path, folder: Path, cache: Path) -> dict[str, Any]:
    """Solve the continuous base book by bisection, without reading production signals as input."""
    if cache.is_symlink() or cache.stat().st_size > 32_000_000:
        raise ValueError("unexpected normalized fact cache")
    content = cache.read_bytes()
    if hashlib.sha256(content).hexdigest() != FACTS:
        raise ValueError("independent normalized fact digest mismatch")
    facts = json.loads(content)
    amounts: dict[str, np.ndarray] = {}
    marks = archive_marks(archive, "2014-01-02", "2025-12-31", historical_amounts=amounts)
    first = marks.dates.index("2014-12-31")
    exported: dict[str, dict[str, float]] = defaultdict(dict)
    target_file = folder / "targets.csv.gz"
    with gzip.open(target_file, "rt", encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            day = row["date"]
            if (
                row["signal_date"] != marks.dates[marks.dates.index(day) - 1]
                or row["symbol"] in exported[day]
            ):
                raise ValueError("invalid target timing or duplicate")
            exported[day][row["symbol"]] = float(row["target"])
    with (folder / "daily.csv").open(encoding="utf-8-sig", newline="") as file:
        journal = list(csv.DictReader(file))
    cash = 100_000.0
    units: dict[str, float] = {}
    records = []
    errors = 0.0
    for i, record in zip(range(first, len(marks.dates)), journal, strict=True):
        day = marks.dates[i]
        if record["date"] != day:
            raise ValueError("misaligned reference day")
        members = marks.members[i] | {"SPY"}
        rebalance = (i - first) % 21 == 0
        target = {}
        if rebalance:
            target, count = _core_targets(marks, amounts, facts, i - 1, set(units))
            actual = exported.pop(day, {})
            if actual.keys() != target.keys() or any(
                not isclose(actual[s], w, abs_tol=1e-12) for s, w in target.items()
            ):
                raise ValueError(
                    f"{day}: different target weights, unmatched {sorted(actual.keys() ^ target.keys())}"
                )
            records.append(
                {
                    "signal": marks.dates[i - 1],
                    "execution": day,
                    "eligible": count,
                    "names": len(target) - 1,
                }
            )
        unknown = {
            s
            for s in units
            if not np.isfinite(marks.prices[s][i])
            or (s not in members and not marks.tradable[s][i])
        }
        before = {s: float(q * marks.prices[s][i - int(s in unknown)]) for s, q in units.items()}
        nav = cash + fsum(before.values())
        if rebalance or unknown or units.keys() - members:
            fixed = {
                s: v
                for s, v in before.items()
                if s in members and s not in unknown and (not rebalance or not marks.tradable[s][i])
            }
            wanted = {s: w for s, w in target.items() if s in members and marks.tradable[s][i]}
            locked, weight = fsum(fixed.values()), fsum(wanted.values())
            names = wanted.keys() | before.keys()
            lo, hi = 0.0, nav
            value: dict[str, float] = {}
            for _ in range(55):
                post = (lo + hi) / 2
                budget = min(post, max(0.0, post - locked) / weight) if weight else 0.0
                value = {**fixed, **{s: budget * w for s, w in wanted.items()}}
                gross = fsum(abs(value.get(s, 0) - before.get(s, 0)) for s in names)
                if post + 0.0015 * gross <= nav:
                    lo = post
                else:
                    hi = post
            cash = lo - fsum(value.values())
            units = {s: float(v / marks.prices[s][i]) for s, v in value.items() if v > 1e-8}
            nav = lo
        errors = max(errors, abs(nav - float(record["nav"])), abs(cash - float(record["cash"])))
        if errors > 1e-5:
            raise ValueError(f"{day}: primary bisection ledger mismatch {errors}")
    if exported:
        raise ValueError("unexpected additional target dates")
    return {
        "check": "PASS",
        "strategy": "core_quality",
        "method": "independent ranks and bisection",
        "shared": "Normalized 10-K values and historical issuer crosswalk",
        "facts_sha256": FACTS,
        "targets_sha256": hashlib.sha256(target_file.read_bytes()).hexdigest(),
        "decisions": len(records),
        "dates": records,
        "max_nav_or_cash_error": errors,
    }


def run(
    directories: list[Path],
    archive: Path | None,
    initial: float,
    fee_bp: float,
    slippage_bp: float,
    facts: Path | None = None,
) -> dict[str, Any]:
    names = [d.name for d in directories]
    if len(set(names)) != len(names):
        raise ValueError("duplicate strategy directory name")
    source = None
    if archive is not None:
        with (directories[0] / "daily.csv").open(encoding="utf-8-sig") as fh:
            dates = [row["date"] for row in csv.DictReader(fh)]
        source = archive_marks(archive, dates[0], dates[-1])
    reports = {}
    for directory in directories:
        result = verify_directory(
            directory,
            initial_cash=initial,
            fee_bp=fee_bp,
            slippage_bp=slippage_bp,
            reference=source,
        )
        reports[directory.name] = result
        print(
            f"{directory.name}: {result['sessions']} returns, {result['trades']} executions, {len(result['unpriced_exits'])} unresolved exits",
            flush=True,
        )
    primary = None
    if facts is not None:
        if (
            archive is None
            or "core_quality" not in names
            or (initial, fee_bp, slippage_bp) != (100000, 10, 5)
        ):
            raise ValueError("primary audit requires pinned archive and core_quality at base costs")
        primary = audit_primary(archive, directories[names.index("core_quality")], facts)
    return {
        "checked_at": datetime.now(UTC).isoformat(),
        "accounting": "ADJUSTED_CLOSE",
        "source_digests": PINS if archive is not None else {},
        "fee_bp": fee_bp,
        "slippage_bp": slippage_bp,
        "checks": reports,
        "primary_replication": primary,
        "limitations": [
            "No PIT certification",
            "No liquidation-price certification",
            "Only core_quality rankings checked" if primary else "No signal ranking validation",
        ],
    }


def _paired_annual_draws(rng: np.random.Generator, values: np.ndarray, width: int) -> np.ndarray:
    """Precompute wrapped block returns by sliding windows, not prefix subtraction."""
    size = len(values)
    starts = rng.integers(size, size=(10_000, math.ceil(size / width)))
    doubled = np.log1p(np.concatenate([values, values]))
    paths = np.zeros((10_000, values.shape[1]))
    for length in sorted({width, size % width} - {0}):
        # For the shorter final block only the last start is relevant.
        slides = np.lib.stride_tricks.sliding_window_view(doubled, length, axis=0)
        sums = slides[:size].sum(axis=-1)
        if length == width:
            for column in range(size // width):
                paths += sums[starts[:, column]]
        else:
            paths += sums[starts[:, -1]]
    return np.exp(paths * (252 / size)) - 1


def _depth(wealth: np.ndarray) -> tuple[float, int, int]:
    high, worst, span, longest = 1.0, 0.0, 0, 0
    for v in wealth:
        high = max(high, v)
        worst = min(worst, v / high - 1)
        span = span + 1 if v / high < 1 - 1e-14 else 0
        longest = max(longest, span)
    return float(worst), longest, span


def _verify_tables(
    folder: Path, dates: list[str], names: list[str], returns: np.ndarray, metrics: dict[str, Any]
) -> dict[str, Any]:
    """Cross-check displayed rolling, annual and full-window exports as well as path risk."""
    wealth = np.vstack((np.ones(len(names)), np.cumprod(1 + returns, axis=0)))
    n = len(dates)
    years = np.array([int(d[:4]) for d in dates])
    annual = [
        [int(np.flatnonzero(years == y)[0]), int(np.flatnonzero(years == y)[-1]) + 1]
        for y in np.unique(years)
    ]
    periods = {
        "annual": annual,
        "windows": [[i, i + 63] for i in range(0, n - 62, 63)],
        "rolling": [[i, i + 252] for i in range(n - 251)],
    }
    if names[-1] != "SPTR" or len(set(names)) != len(names) or set(names) != set(metrics):
        raise ValueError("mislabelled risk series")
    reporting = any((folder / (key + ".csv")).exists() for key in periods)
    if not reporting and len(names) == 43:
        raise ValueError("missing full research exports")
    totals, section_counts = {}, {}
    active_by_period = {}
    largest = 0.0
    for section, bounds in periods.items():
        a, b = np.array(bounds).T
        amounts = wealth[b] / wealth[a] - 1
        totals[section] = amounts
        active_by_period[section] = amounts - amounts[:, [-1]]
        if reporting:
            table = pd.read_csv(folder / (section + ".csv"))
            if len(table) != len(names) * len(a) or set(table.strategy) != set(names):
                raise ValueError(f"{section}: missing or extra paths")
            section_counts[section] = len(table)
            first, last = [dates[i] for i in a], [dates[j - 1] for j in b]
            for j, name in enumerate(names):
                rows = table.loc[table.strategy == name]
                if (
                    rows.start.tolist() != first
                    or rows.end.tolist() != last
                    or rows.sessions.tolist() != (b - a).tolist()
                ):
                    raise ValueError(f"{name}: misaligned {section} calendar")
                observed = rows[["return", "benchmark_return", "excess"]].to_numpy(float)
                compare = np.column_stack(
                    (amounts[:, j], amounts[:, -1], active_by_period[section][:, j])
                )
                np.testing.assert_allclose(
                    observed, compare, atol=1e-10, rtol=0, err_msg=f"{name}: {section} returns"
                )
                largest = max(largest, float(np.max(abs(observed - compare))))
    benchmark = returns[:, -1]
    market = wealth[-1, -1] ** (252 / n) - 1
    cutoff = n // 63 * 63
    compared = 0
    for j, name in enumerate(names):
        record = metrics[name]
        daily = returns[:, j]
        te = np.std(daily - benchmark, ddof=1) * math.sqrt(252)
        volatility = np.std(daily, ddof=1) * math.sqrt(252)
        year_excess = active_by_period["annual"][:, j]
        best = int(np.unique(years)[int(year_excess.argmax())])
        keep = years != best
        rest = np.prod(1 + returns[keep][:, [j, -1]], axis=0) ** (252 / keep.sum())
        windows = active_by_period["windows"][:, j]
        rolling = active_by_period["rolling"][:, j]
        dd, lag, _ = _depth(wealth[1:, j])
        relative, longest, current = _depth(wealth[1:, j] / wealth[1:, -1])
        exp = {
            "total_return": wealth[-1, j] - 1,
            "cagr": wealth[-1, j] ** (252 / n) - 1,
            "excess_cagr": wealth[-1, j] ** (252 / n) - 1 - market,
            "max_drawdown": dd,
            "max_drawdown_sessions": lag,
            "relative_max_drawdown": relative,
            "longest_underperformance_sessions": longest,
            "ongoing_underperformance_sessions": current,
            "annual_wins": int((year_excess > 1e-14).sum()),
            "best_active_year": best,
            "without_best_year": rest[0] - rest[1],
            "windows": len(windows),
            "wins": int((windows > 1e-14).sum()),
            "win_rate": (windows > 1e-14).mean(),
            "mean_window_excess": windows.mean(),
            "worst_window_excess": windows.min(),
            "full_window_excess": wealth[cutoff, j] - wealth[cutoff, -1],
            "up_windows": int((totals["windows"][:, -1] > 0).sum()),
            "down_windows": int((totals["windows"][:, -1] < 0).sum()),
            "rolling_win_rate": (rolling > 1e-14).mean(),
            "rolling_worst_excess": rolling.min(),
            "volatility": volatility,
            "tracking_error": te,
            "information_ratio": np.mean(daily - benchmark) * 252 / te if te > 1e-14 else None,
        }
        centered = benchmark - benchmark.mean()
        vol = np.std(benchmark, ddof=1) * math.sqrt(252)
        exp["beta"] = daily @ centered / (centered @ centered) if vol > 1e-14 else None
        for key, mask in (("up_capture", benchmark > 0), ("down_capture", benchmark < 0)):
            exp[key] = daily[mask].sum() / benchmark[mask].sum() if mask.any() else None
        if min(vol, volatility) > 1e-14:
            risk = min(vol, volatility)
            gap = np.prod(1 + daily * risk / volatility) ** (252 / n) - np.prod(
                1 + benchmark * risk / vol
            ) ** (252 / n)
            matched = record["risk_matched_diagnostic"]["excess_cagr"]
            np.testing.assert_allclose(matched, gap, rtol=0, atol=1e-10)
            largest = max(largest, float(abs(matched - gap)))
            compared += 1
        for key, value in exp.items():
            actual = record[key]
            if value is None:
                if actual is not None:
                    raise ValueError(f"{name}: undefined {key}")
            elif actual is None or not math.isfinite(actual) or abs(actual - value) > 1e-10:
                raise ValueError(f"{name}: {key} expected {value}, got {actual}")
            else:
                largest = max(largest, float(abs(actual - value)))
            compared += 1
    return {
        "csv_rows": section_counts,
        "metric_comparisons": compared,
        "max_absolute_error": largest,
    }


def audit_inference(run_dir: Path) -> dict[str, Any]:
    """Recompute the A1 family statistics directly from each raw daily ledger."""
    saved = json.loads((run_dir / "inference.json").read_bytes())
    settings = saved["settings"]
    frame = pd.read_csv(run_dir / "returns.csv.gz", index_col="date")
    if (
        settings["benchmark"] != "SPTR"
        or settings["seed"] != 20261227
        or settings["draws"] != 10000
    ):
        raise ValueError("inference settings do not match the A1 protocol")
    rules = [s for s in frame.columns if s != "SPTR"]
    if settings["family_size"] != 42 or settings["family"] != rules or len(rules) > 42:
        raise ValueError("inference family mismatch")
    series = []
    for name in rules:
        if name == "SPY":
            series.append(frame[name].to_numpy(float))
            continue
        if not re.fullmatch(r"[A-Za-z0-9_]+", name):
            raise ValueError("invalid strategy identifier")
        path = (run_dir / name / "daily.csv").resolve()
        if not path.is_relative_to(run_dir.resolve()):
            raise ValueError("journal outside the run")
        raw = pd.read_csv(
            path,
            index_col="date",
            converters={"nav": float, "spy_return": float, "sptr_return": float},
        )
        if not raw.index[1:].equals(frame.index):
            raise ValueError(f"{name}: nonaligned source dates")
        levels = raw["nav"].to_numpy(float)
        series.append(levels[1:] / np.r_[100_000, levels[1:-1]] - 1)
        for label in ("SPY", "SPTR"):
            np.testing.assert_allclose(
                raw[label.lower() + "_return"].to_numpy()[1:], frame[label], atol=1e-13, rtol=0
            )
    values = np.column_stack([*series, frame["SPTR"].to_numpy(float)])
    np.testing.assert_allclose(values[:, :-1], frame[rules].to_numpy(), atol=1e-12, rtol=0)
    n = len(values) // 63
    if n < 20:
        raise ValueError("not enough full windows to audit inference")
    tables = _verify_tables(
        run_dir, frame.index.tolist(), [*rules, "SPTR"], values, saved["metrics"]
    )
    groups = (1 + values[: 63 * n]).reshape(n, 63, -1).prod(axis=1) - 1
    paired = groups[:, :-1] - groups[:, [-1]]
    sample = paired.mean(axis=0)
    checks = {}
    for block in (2, 4, 6):
        rng = np.random.default_rng([20261227, block])
        starts = rng.integers(n, size=(10000, math.ceil(n / block)))
        indices = ((starts[:, :, None] + np.arange(block)) % n).reshape(10000, -1)[:, :n]
        # Work one series at a time to keep peak allocation independent of family size.
        means = np.column_stack([x[indices].mean(axis=1) for x in paired.T])
        centered = np.column_stack([(x - x.mean())[indices].mean(axis=1) for x in paired.T])
        extreme = centered.max(axis=1)
        interval = np.quantile(means, [0.025, 0.975], axis=0)
        p = (1 + (extreme[:, None] >= sample - 1e-14).sum(axis=0)) / 10001
        if len(rules) < 42:
            unadjusted = (1 + (centered >= sample - 1e-14).sum(axis=0)) / 10001
            p = np.maximum(p, np.minimum(1, 42 * unadjusted))
        yearly = _paired_annual_draws(rng, values, 63 * block)
        ci = np.quantile(yearly[:, :-1] - yearly[:, [-1]], [0.025, 0.975], axis=0)
        worst = 0.0
        for j, name in enumerate(rules):
            record = saved["metrics"][name]
            estimate = record["bootstrap"][str(block)]
            actual = np.array([*estimate["ci95"], estimate["p_adjusted"], *estimate["cagr_ci95"]])
            expected = np.array([*interval[:, j], p[j], *ci[:, j]])
            np.testing.assert_allclose(
                actual, expected, atol=1e-10, rtol=0, err_msg=f"{name} inference"
            )
            worst = max(worst, float(abs(actual - expected).max()))
            if block == 4:
                headline = np.array([*record["ci95"], record["p_adjusted"], *record["cagr_ci95"]])
                np.testing.assert_allclose(
                    headline, expected, atol=1e-10, rtol=0, err_msg=f"{name} primary inference"
                )
            if record["wins"] != int((paired[:, j] > 1e-14).sum()):
                raise ValueError(f"{name}: win count mismatch")
        checks[str(block)] = {"max_absolute_error": worst, "comparisons": len(rules)}
    return {
        "check": "PASS",
        "draws": 10_000,
        "sessions": len(values),
        "windows": n,
        "tail": len(values) % 63,
        "rules": rules,
        "blocks": checks,
        "path_diagnostics": tables,
        "inference_sha256": hashlib.sha256((run_dir / "inference.json").read_bytes()).hexdigest(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directories", nargs="+", type=Path)
    parser.add_argument("--archive", type=Path, help="LocalData root for the AM-20261227-A1 inputs")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--inference", type=Path, help="Also audit an A1 run directory with inference.json"
    )
    parser.add_argument(
        "--facts",
        type=Path,
        help="Pinned normalized filings JSON for independent core_quality replay",
    )
    parser.add_argument("--initial", type=float, default=100_000)
    parser.add_argument("--fee-bp", type=float, default=10)
    parser.add_argument("--slippage-bp", type=float, default=5)
    args = parser.parse_args()
    result = run(
        args.directories, args.archive, args.initial, args.fee_bp, args.slippage_bp, args.facts
    )
    if args.inference:
        result["inference_replication"] = audit_inference(args.inference)
    body = json.dumps(result, allow_nan=False, ensure_ascii=False, indent=2)
    with args.output.open("x", encoding="utf8") as fh:
        fh.write(body + "\n")


if __name__ == "__main__":
    main()
