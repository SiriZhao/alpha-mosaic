"""Attribute three audited development journals using dated archive metadata.

Run as python -m scripts.attribution_archive from the source root. No new
decisions are made. Source switches and market states are diagnostics only.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import zipfile
from bisect import bisect_left
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, cast
from zoneinfo import ZoneInfo

import exchange_calendars as xcals
import numpy as np
import pandas as pd

from scripts.verify_enhanced import FACTS, PINS, _class_id

BOOKS = ("large_profit", "core_quality", "earnings_core")
FACTOR_PINS = {
    "ff5.zip": "29ab4cd571e8bf181e2ec4146223f086bd335a74c42890bfdef51b966fa7e69e",
    "mom.zip": "f85df2c620ed02244006c06f6f69d04f745265a2dcc6464ff840faf30e017b41",
}
UNMAPPED, CASH, ETF = "UNMAPPED", "CASH", "SPY_CORE"
ALIASES = {
    "Technology": "Information Technology",
    "Health": "Health Care",
    "Healthcare": "Health Care",
    "Telecommunications Services": "Telecommunication Services",
}
VALUES = [
    "gross_usd",
    "cost_usd",
    "net_usd",
    "linked_gross_usd",
    "linked_cost_usd",
    "linked_net_usd",
    "te_gross",
    "te_cost",
    "te_net",
]


def _sha(path: Path, expected: str | None = None) -> str:
    if path.is_symlink():
        raise ValueError("symlink in input")
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if expected is not None and expected != digest:
        raise ValueError(f"checksum mismatch for {path.name}")
    return digest


class Histories:
    """Strictly earlier dated issuer maps and admitted annual statements."""

    def __init__(self, data: dict[str, Any]):
        self.maps = data["links"]
        self.sectors = data["sectors"]
        self.dates = sorted(self.maps)
        self.facts = {}
        ny = ZoneInfo("America/New_York")
        for cik, records in data["filings"].items():
            self.facts[str(cik)] = [
                (
                    date.fromisoformat(row["filed"]),
                    date.fromisoformat(row["period"]),
                    datetime.fromisoformat(row["accepted_at"]).astimezone(ny).date(),
                    row["assets"],
                )
                for row in records
            ]

    def labels(self, day: str, symbol: str) -> tuple[str, str, str, str]:
        if symbol in {"SPY", "$cash_drag"}:
            code = ETF if symbol == "SPY" else CASH
            return code, code, code, code
        i = bisect_left(self.dates, day) - 1
        today = date.fromisoformat(day)
        if i < 0 or (today - date.fromisoformat(self.dates[i])).days > 45:
            return UNMAPPED, UNMAPPED, UNMAPPED, UNMAPPED
        key, code = self.dates[i], _class_id(symbol, day)
        number = self.maps[key].get(code)
        if not number or (
            symbol == "DIS" and number != (1744489 if day >= "2019-03-20" else 1001039)
        ):
            return UNMAPPED, UNMAPPED, UNMAPPED, UNMAPPED
        issuer = str(number)
        raw = self.sectors.get(key, {}).get(code) or UNMAPPED
        sector = ALIASES.get(raw, raw)
        usable = [
            (period, value)
            for filed, period, accepted, value in self.facts.get(issuer, ())
            if 0 < (today - filed).days <= 460
            and 0 <= (today - period).days <= 550
            and accepted < today
        ]
        size = UNMAPPED
        if usable:
            latest = max(p for p, _ in usable)
            values = [v for p, v in usable if p == latest]
            if len(values) == 1 and values[0] and np.isfinite(values[0]) and values[0] > 0:
                total = values[0]
                size = "GE_100B" if total >= 1e11 else "10_TO_100B" if total >= 1e10 else "LT_10B"
        return issuer, raw, sector, size


def _labels(frame: pd.DataFrame, when: str, maps: Histories) -> pd.DataFrame:
    table = [maps.labels(d, s) for d, s in zip(frame[when], frame["symbol"], strict=True)]
    return pd.DataFrame(
        table, columns=pd.Index(["issuer", "raw_sector", "sector", "assets_usd"]), index=frame.index
    )


def sources(root: Path) -> pd.DataFrame:
    path = root / "wide/prices.parquet"
    _sha(path, PINS["wide/prices.parquet"])
    days = xcals.get_calendar("XNYS").sessions_in_range("2014-01-02", "2025-12-31")
    rows = pd.read_parquet(
        path,
        columns=["date", "ticker", "source", "adj_close"],
        filters=[("date", ">=", datetime(2014, 1, 2)), ("date", "<=", datetime(2025, 12, 31))],
    )
    rows = rows.loc[np.isfinite(rows["adj_close"]) & (rows["adj_close"] > 0)]
    table = rows.pivot(index="date", columns="ticker", values="source").reindex(index=days)
    table.index = days.strftime("%Y-%m-%d")
    return table


def _matrix(rows: pd.DataFrame, key: str, dates: pd.Index, symbols: pd.Index) -> np.ndarray:
    if not np.isfinite(rows[key].to_numpy(float)).all() or not set(rows["date"]) <= set(dates):
        raise ValueError(f"invalid audited field {key}")
    amounts = cast(
        pd.DataFrame, rows.groupby(["date", "symbol"], observed=True)[key].sum().unstack()
    )
    # Journal sparsity means no position or no fill. Never fill market observations.
    return amounts.reindex(index=dates, columns=symbols).fillna(0).to_numpy(dtype=float)


def contributions(
    daily: pd.DataFrame, positions: pd.DataFrame, trades: pd.DataFrame, initial: float
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Independently matrix-rebuild arithmetic, linked and portfolio risk contributions."""
    dates = pd.Index(daily["date"])
    names = pd.Index(sorted(set(positions["symbol"]) | set(trades["symbol"])))
    nav = daily["nav"].to_numpy(float)
    start = np.r_[initial, nav[1:-1]]
    benchmark = daily["sptr_return"].to_numpy(float)[1:]
    wealth = np.cumprod(1 + benchmark)
    growth = wealth[-1] / wealth
    strategy = nav[1:] / start - 1
    active = strategy - benchmark
    te = active.std(ddof=1) * np.sqrt(252)
    if not np.isfinite(te) or te < 1e-12:
        raise ValueError("TE decomposition requires nonzero tracking error")
    marginal = (active - active.mean()) * 252 / ((len(active) - 1) * te * start)
    marks = _matrix(
        positions.assign(amount=positions.quantity * positions.price), "amount", dates, names
    )
    principal = _matrix(
        trades.assign(amount=trades.quantity * trades.price), "amount", dates, names
    )
    fees = _matrix(trades.assign(cost=trades.commission + trades.slippage), "cost", dates, names)
    fees[1] += fees[0]
    prior = marks[:-1]
    gross = marks[1:] - prior - principal[1:]
    opening_reserve = start - prior.sum(axis=1)
    prior = np.column_stack([prior, opening_reserve])
    gross = np.column_stack([gross, np.zeros(len(start))])
    costs = np.column_stack([fees[1:], np.zeros(len(start))])
    relative = gross - prior * benchmark[:, None]
    np.testing.assert_allclose((relative - costs).sum(axis=1), active * start, atol=1e-6, rtol=0)
    symbols = np.r_[names.to_numpy(), np.array(["$cash_drag"])]
    i, j = np.nonzero((prior != 0) | (gross != 0) | (costs != 0))
    g, c, a = gross[i, j], costs[i, j], relative[i, j]
    contrib = pd.DataFrame(
        {
            "date": dates.to_numpy()[i + 1],
            "prior": dates.to_numpy()[i],
            "symbol": symbols[j],
            "weight": prior[i, j] / start[i],
            "gross_usd": g,
            "cost_usd": c,
            "net_usd": g - c,
            "linked_gross_usd": a * growth[i],
            "linked_cost_usd": -c * growth[i],
            "linked_net_usd": (a - c) * growth[i],
            "te_gross": a * marginal[i],
            "te_cost": -c * marginal[i],
            "te_net": (a - c) * marginal[i],
        }
    )
    contrib["sleeve"] = np.select(
        [contrib.symbol == "$cash_drag", contrib.symbol == "SPY"], [CASH, ETF], default="STOCKS"
    )
    np.testing.assert_allclose(
        contrib[["net_usd", "linked_net_usd"]].sum().to_numpy(float),
        [nav[-1] - initial, nav[-1] - initial * wealth[-1]],
        rtol=0,
        atol=1e-5,
    )
    np.testing.assert_allclose(contrib["te_net"].sum(), te, rtol=0, atol=1e-12)
    lag = np.r_[1.0, wealth[:-1]]
    dd = lag / np.maximum.accumulate(lag) - 1
    history = pd.DataFrame(
        {
            "date": dates[1:],
            "year": dates[1:].str[:4],
            "strategy": strategy,
            "benchmark": benchmark,
            "lagged_sptr_drawdown": np.select(
                [dd <= -0.20, dd <= -0.10], ["GE_20_PCT", "10_TO_20_PCT"], default="LT_10_PCT"
            ),
        }
    )
    history["annual_sptr"] = np.where(
        (1 + history.benchmark).groupby(history.year).transform("prod") >= 1,
        "NONNEGATIVE",
        "NEGATIVE",
    )
    return contrib, history


def reconcile(frame: pd.DataFrame, check: dict[str, Any]) -> dict[str, float]:
    """Test regrouped outcomes against the separate transaction-by-transaction auditor."""
    reconciled = frame.groupby("symbol")[VALUES].sum()
    keys = check["attribution"]["SPTR"]["components"]
    expected = {r["symbol"]: r for r in keys}
    max_net = max_linked = max_te = 0.0
    if set(reconciled.index) != set(expected) - {"$commission", "$slippage"}:
        raise ValueError("missing audited instrument")
    for symbol, row in reconciled.iterrows():
        reference = expected[symbol]
        max_net = max(max_net, abs(row["net_usd"] - check["net_pnl_usd"].get(symbol, 0.0)))
        max_linked = max(max_linked, abs(row["linked_gross_usd"] - reference["active_dollars"]))
        max_te = max(max_te, abs(row["te_gross"] - reference["tracking_error"]))
    for key, col, prec in (
        ("active_dollars", "linked_cost_usd", 1e-5),
        ("tracking_error", "te_cost", 1e-12),
    ):
        target = expected["$commission"][key] + expected["$slippage"][key]
        if abs(frame[col].sum() - target) > prec:
            raise ValueError(f"cost mismatch for {col}")
    if max_net > 1e-5 or max_linked > 1e-5 or max_te > 1e-12:
        raise ValueError("attribution disagrees with independent journal verification")
    return {
        "net_usd": float(max_net),
        "linked_gross_usd": float(max_linked),
        "te_gross": float(max_te),
    }


def _add_source(rows: pd.DataFrame, source: pd.DataFrame, trades: pd.DataFrame) -> pd.DataFrame:
    result = rows.copy()
    exits = set(
        zip(
            trades.loc[trades.reason.str.startswith("UNPRICED"), "date"],
            trades.loc[trades.reason.str.startswith("UNPRICED"), "symbol"],
            strict=True,
        )
    )
    stock = result["symbol"] != "$cash_drag"
    records = result.loc[stock]
    before = source.index.get_indexer(records["prior"])
    after = source.index.get_indexer(records["date"])
    names = source.columns.get_indexer(records["symbol"])
    if min(before.min(), after.min(), names.min()) < 0:
        raise ValueError("source matrix missing a required day or ticker")
    panel = source.to_numpy(dtype=object)
    from_source = pd.Series(panel[before, names], index=records.index).fillna(UNMAPPED)
    to_source = pd.Series(panel[after, names], index=records.index).fillna(UNMAPPED)
    unknown = (from_source == UNMAPPED) | (to_source == UNMAPPED)
    unpriced = [(d, s) in exits for d, s in zip(records["date"], records["symbol"], strict=True)]
    state = np.select(
        [unpriced, records["weight"] == 0, unknown, from_source != to_source],
        ["UNPRICED_EXIT", "ENTRY", UNMAPPED, "SWITCH"],
        default="SAME",
    )
    result["source_status"] = CASH
    result["source_before"] = CASH
    result["source_after"] = CASH
    result.loc[stock, "source_status"] = state
    result.loc[stock, "source_before"] = from_source
    result.loc[stock, "source_after"] = to_source
    return result


def source_windows(targets: pd.DataFrame, source: pd.DataFrame) -> pd.DataFrame:
    """Labels in the 126 exchange sessions up to and including each signal."""
    rows = []
    for signal, ticker in zip(targets.signal_date, targets.symbol, strict=True):
        end = int(source.index.get_indexer([signal])[0])
        if end < 125 or ticker not in source.columns:
            raise ValueError("source matrix missing a required lookback")
        labels = source[ticker].iloc[end - 125 : end + 1]
        values = sorted(set(labels.dropna()))
        state = "INCOMPLETE" if labels.isna().any() else "MIXED" if len(values) > 1 else "SINGLE"
        rows.append((state, "|".join(values)))
    return pd.DataFrame(rows, columns=pd.Index(["source_window", "labels"]), index=targets.index)


def issuer_checks(
    frame: pd.DataFrame, when: str, maps: Histories
) -> tuple[dict[str, Any], pd.DataFrame]:
    stocks = frame.loc[frame.symbol != "SPY"].copy()
    stocks["issuer"] = _labels(stocks, when, maps)["issuer"]
    unknown = stocks.loc[stocks.issuer == UNMAPPED]
    known = stocks.loc[stocks.issuer != UNMAPPED]
    if known.empty:
        raise ValueError("no issuer-level coverage")
    grouped = (
        known.groupby([when, "issuer"])
        .agg(
            symbols=("symbol", lambda x: "|".join(sorted(x))),
            classes=("symbol", "nunique"),
            weight=("weight", "sum"),
        )
        .reset_index()
    )
    multi = grouped.loc[grouped.classes > 1]
    over = grouped.loc[grouped.weight > 0.05 + 1e-12]
    peak = grouped.loc[grouped.weight.idxmax()]
    info = {
        "dates": int(frame[when].nunique()),
        "stock_rows": len(stocks),
        "unknown_rows": len(unknown),
        "unknown_weight_mean": float(unknown.weight.sum() / frame[when].nunique()),
        "unknown_dates": int(unknown[when].nunique()),
        "known_multiple_class_dates": int(multi[when].nunique()),
        "known_over_five_percent_dates": int(over[when].nunique()),
        "peak_known_weight": float(peak["weight"]),
        "peak_date": peak[when],
        "peak_known_issuer": peak["issuer"],
        "peak_symbols": peak["symbols"],
    }
    return info, grouped.rename(columns={when: "asof"})


def aggregate(rows: pd.DataFrame, key: str, n: int) -> pd.DataFrame:
    grouped = rows.groupby(key, observed=True, dropna=False)
    by_label = cast(pd.DataFrame, grouped[VALUES].sum())
    by_label["rows"] = grouped.size()
    by_label["days"] = grouped["date"].nunique()
    by_label["mean_total_weight"] = cast(pd.Series, grouped["weight"].sum()) / n
    amount = rows.loc[rows.sleeve == "STOCKS", "weight"].sum()
    by_label["stock_weight_share"] = (
        rows.loc[rows.sleeve == "STOCKS"].groupby(key)["weight"].sum() / amount
    ).reindex(by_label.index, fill_value=0)
    return by_label.reset_index()


def market_states(rows: pd.DataFrame, path: pd.DataFrame) -> pd.DataFrame:
    """Split original holdings by date. Never simulate re-entry into a state."""
    daily = path.set_index("date").copy()
    for sleeve in ["STOCKS", ETF, CASH]:
        parts = rows.loc[rows.sleeve == sleeve].groupby("date")
        for field in ("weight", "linked_net_usd", "te_net"):
            daily[sleeve + "_" + field] = parts[field].sum().reindex(daily.index, fill_value=0)
    records = []
    for key in ("year", "annual_sptr", "lagged_sptr_drawdown"):
        for label, segment in daily.groupby(key):
            x, y = segment.benchmark.to_numpy(float), segment.strategy.to_numpy(float)
            yr, xr = np.prod(1 + y) - 1, np.prod(1 + x) - 1
            info = {
                "partition": key,
                "label": label,
                "days": len(x),
                "sptr": xr if key == "year" else None,
                "strategy": yr if key == "year" else None,
                "excess": yr - xr if key == "year" else None,
                "mean_active_daily": (y - x).mean(),
                "beta": np.cov(x, y)[0, 1] / np.var(x, ddof=1)
                if len(x) > 1 and np.std(x) > 0
                else None,
            }
            for col in daily.columns:
                if col.endswith("_weight"):
                    info[col] = segment[col].mean()
                elif col.endswith(("_usd", "_te_net")):
                    info[col] = segment[col].sum()
            for field in ("linked_net_usd", "te_net"):
                info[field] = sum(info[s + "_" + field] for s in ["STOCKS", ETF, CASH])
            records.append(info)
    return pd.DataFrame(records)


def stress(
    case_paths: pd.DataFrame,
    cases: dict[str, Any],
    rows: pd.DataFrame,
    path: pd.DataFrame,
    initial: float,
) -> pd.DataFrame:
    """Recover stress outcomes from exported return paths, not headline metrics."""
    if not isinstance(case_paths.index, pd.DatetimeIndex) or list(
        case_paths.index.strftime("%Y-%m-%d")
    ) != list(path.date):
        raise ValueError("misaligned stress dates")
    stock_pnl = (
        rows.loc[rows.sleeve == "STOCKS"]
        .groupby("symbol")["net_usd"]
        .sum()
        .sort_values(ascending=False)
    )
    top = list(stock_pnl.index[:3])
    if list(cases["base"]["top"]) != list(stock_pnl.index[:10]):
        raise ValueError("top ten ranking does not match the net arithmetic ledger")
    np.testing.assert_allclose(
        np.array(list(cases["base"]["top"].values())),
        stock_pnl.to_numpy(float)[:10],
        atol=1e-6,
        rtol=0,
    )
    expected = {f"drop_{i + 1}": [name] for i, name in enumerate(top)}
    expected["drop_three"] = top
    expected["cost_30_drop_1"] = top[:1]
    for label, names in expected.items():
        if cases[label]["exclude"] != names:
            raise ValueError(f"{label}: different exclusions")
    if set(case_paths.columns) != set(cases):
        raise ValueError("missing stress case")
    np.testing.assert_allclose(
        case_paths["base"], path.strategy.to_numpy(float), rtol=0, atol=1e-12
    )
    n = len(path)
    benchmark = np.prod(1 + path.benchmark.to_numpy(float)) ** (252 / n) - 1
    out = []
    for name, case in cases.items():
        returns = case_paths[name].to_numpy(float)
        if not np.isfinite(returns).all() or np.min(returns) <= -1:
            raise ValueError("invalid stress series")
        wealth = np.r_[1.0, np.cumprod(1 + returns)]
        drawdown = np.min(wealth / np.maximum.accumulate(wealth) - 1)
        rate = wealth[-1] ** (252 / n) - 1
        capital = 10_000 if name == "integer_proxy" else initial
        np.testing.assert_allclose(
            [rate, rate - benchmark, drawdown],
            [case["cagr"], case["excess_cagr"], case["max_drawdown"]],
            rtol=0,
            atol=1e-10,
        )
        np.testing.assert_allclose(wealth[-1] * capital, case["ending_nav"], rtol=0, atol=1e-5)
        out.append(
            {
                "case": name,
                "initial_usd": capital,
                "ending_usd": wealth[-1] * capital,
                "excluded_symbols": "|".join(case["exclude"]),
                "cagr": rate,
                "excess_cagr": rate - benchmark,
                "drawdown": drawdown,
                "reported_unpriced": case["unpriced_exits"],
                "reported_removals": case["forced_exits"],
                "reported_phase": case["phase"],
                "reported_bp": case["bp"],
            }
        )
    return pd.DataFrame(out)


def signal_exposure(rows: pd.DataFrame, targets: pd.DataFrame) -> pd.DataFrame:
    """Map a held return to the latest target in force at the previous close."""
    lookup = targets.set_index(["date", "symbol"])["source_window"]
    dates = pd.Index(sorted(targets.date.unique()))
    stocks = rows.loc[rows.sleeve == "STOCKS"].copy()
    asof = np.where(stocks.weight.to_numpy(float) > 0, stocks["prior"], stocks["date"])
    slots = dates.searchsorted(asof, side="right") - 1
    if min(slots) < 0 or lookup.index.duplicated().any():
        raise ValueError("invalid attribution schedule")
    keys = pd.MultiIndex.from_arrays([dates.take(slots), stocks.symbol])
    stocks["planned_source"] = lookup.reindex(keys).fillna("NO_CURRENT_TARGET").to_numpy()
    return stocks


def _read(root: Path, file: str, numeric: tuple[str, ...]) -> pd.DataFrame:
    return pd.read_csv(
        root / file, converters={key: float for key in numeric}, keep_default_na=False
    )


def attribution(
    root: Path, check: dict[str, Any], source: pd.DataFrame, maps: Histories, output: Path
) -> dict[str, Any]:
    if check["check"] != "PASS" or check["marks"] != "INDEPENDENT_ARCHIVE":
        raise ValueError("require verified external marks")
    manifest = json.loads((root / "complete.json").read_bytes())
    files = {}
    audited = ("daily.csv", "trades.csv.gz", "positions.csv.gz", "pnl.csv.gz")
    for name in (*audited, "targets.csv.gz", "paths.parquet", "cases.json"):
        if not isinstance(manifest[name], str):
            raise ValueError(f"missing digest for {name}")
        files[name] = _sha(root / name, manifest[name])
        if name in audited and check["sha256"][name] != files[name]:
            raise ValueError("inconsistent audit and study inputs")
    daily = _read(root, "daily.csv", ("nav", "sptr_return"))
    cases = json.loads((root / "cases.json").read_bytes())["cases"]
    trades = _read(root, "trades.csv.gz", ("quantity", "price", "commission", "slippage"))
    positions = _read(root, "positions.csv.gz", ("quantity", "price"))
    targets = _read(root, "targets.csv.gz", ("target",)).rename(columns={"target": "weight"})
    positions["weight"] = (
        positions.quantity * positions.price / positions.date.map(daily.set_index("date").nav)
    )
    stocks = targets.loc[targets.symbol != "SPY"].copy()
    if not np.isfinite(positions.weight).all() or not (stocks.weight > 0).all():
        raise ValueError("invalid holdings or planned weights")
    rows, path = contributions(daily, positions, trades, check["initial_cash"])
    residuals = reconcile(rows, check)
    rows = rows.join(_labels(rows, "prior", maps))
    rows = _add_source(rows, source, trades)
    n = len(path)
    target_checks, planned = issuer_checks(targets, "signal_date", maps)
    close_checks, realized = issuer_checks(positions, "date", maps)
    cohorts = stocks.join(source_windows(stocks, source))
    conditional = signal_exposure(rows, cohorts)
    scenarios = stress(
        pd.read_parquet(root / "paths.parquet"),
        cases,
        rows,
        path,
        check["initial_cash"],
    )
    mixes = (
        cohorts.groupby("source_window")
        .agg(
            names=("symbol", "nunique"),
            target_rows=("symbol", "size"),
            signal_dates=("signal_date", "nunique"),
            target_sum=("weight", "sum"),
        )
        .reset_index()
    )
    mixes["mean_weight"] = mixes.target_sum / targets.signal_date.nunique()
    mixes["share_stock_targets"] = mixes.target_sum / stocks.weight.sum()
    output.mkdir(exist_ok=False)

    def save(table: pd.DataFrame, name: str) -> None:
        table.to_csv(
            output / (name + ".csv"), index=False, mode="x", encoding="utf8", float_format="%.17g"
        )

    for field in (
        "sleeve",
        "symbol",
        "issuer",
        "sector",
        "raw_sector",
        "assets_usd",
        "source_status",
        "source_after",
    ):
        save(aggregate(rows, field, n), field)
    save(market_states(rows, path), "market_states")
    save(rows.loc[rows.source_status.isin(["SWITCH", "UNPRICED_EXIT", UNMAPPED])], "source_events")
    save(mixes, "signal_sources")
    save(aggregate(conditional, "planned_source", n), "signal_exposure")
    save(scenarios, "stress")
    events = trades.loc[trades.reason != "REBALANCE", ["date", "symbol", "reason"]]
    linked = events.merge(rows, on=["date", "symbol"], how="left", validate="one_to_one")
    if linked["net_usd"].isna().to_numpy().any():
        raise ValueError("absent forced event in reconstructed components")
    base = cases["base"]
    assumptions = {(r["date"], r["symbol"]): r["removed"] for r in base["assumptions"]}
    unknown = events.loc[events.reason.str.startswith("UNPRICED")]
    if len(assumptions) != base["unpriced_exits"] or set(assumptions) != set(
        zip(unknown.date, unknown.symbol, strict=True)
    ):
        raise ValueError("inconsistent unpriced exit assumptions")
    linked["removed"] = [
        reason == "REMOVAL" or assumptions[(d, s)]
        for reason, d, s in zip(linked.reason, linked.date, linked.symbol, strict=True)
    ]
    if (
        int(linked.removed.sum()) != base["forced_exits"]
        or int(linked.removed.sum()) != base.get("member_removals", base["forced_exits"])
        or len(linked) != base.get("involuntary_exits", len(linked))
    ):
        raise ValueError("issuer removal count differs from journal")
    save(linked, "forced_events")
    missing = positions.copy()
    missing["issuer"] = _labels(positions, "date", maps)["issuer"]
    save(
        missing.loc[missing.issuer == UNMAPPED, ["date", "symbol", "weight"]],
        "unknown_issuer_close",
    )
    save(cohorts[cohorts.source_window != "SINGLE"], "mixed_targets")
    save(planned, "issuer_target")
    save(realized, "issuer_close")
    return {
        "journal_checksums": files,
        "sessions": n,
        "terminal_excess_usd": float(rows.linked_net_usd.sum()),
        "net_pnl_usd": float(rows.net_usd.sum()),
        "tracking_error": float(rows.te_net.sum()),
        "max_symbol_residuals": residuals,
        "issuer_target": target_checks,
        "issuer_close": close_checks,
        "source_events": rows.source_status.value_counts().to_dict(),
        "forced_events": {
            "distinct": len(linked),
            "removed": base["forced_exits"],
            "unpriced": len(assumptions),
            "overlap": sum(assumptions.values()),
        },
        "reports": {f.name: _sha(f) for f in sorted(output.glob("*.csv"))},
    }


def _factor_panel(archive: Path, dates: list[str]) -> np.ndarray:
    arrays = []
    columns = (("ff5.zip", ["Mkt-RF", "SMB", "HML", "RMW", "CMA", "RF"]), ("mom.zip", ["Mom"]))
    for name, header in columns:
        path = archive / "supplement" / name
        _sha(path, FACTOR_PINS[name])
        data: dict[str, list[float]] = {}
        with zipfile.ZipFile(path) as bundle:
            if len(bundle.namelist()) != 1:
                raise ValueError("expected one factor file")
            with bundle.open(bundle.namelist()[0]) as stream:
                reader = csv.reader(line.decode("latin-1") for line in stream)
                found = False
                for row in reader:
                    if row == ["", *header]:
                        found = True
                    elif row and re.fullmatch(r"\d{8}", row[0]):
                        if not found or len(row) != len(header) + 1 or row[0] in data:
                            raise ValueError("invalid factor table")
                        data[row[0]] = [float(value) / 100 for value in row[1:]]
        panel = np.array([data[d.replace("-", "")] for d in dates])
        if not np.isfinite(panel).all() or (panel <= -0.99).any():
            raise ValueError("unavailable factor values")
        arrays.append(panel)
    return np.column_stack(arrays)


def qr_bartlett(x: np.ndarray, y: np.ndarray, lag: int) -> tuple[np.ndarray, np.ndarray]:
    """QR projection, then overlapping sums of the coefficient influence series.

    Outside-observation zeros preserve endpoint counts. Each pair at distance k
    appears (lag+1-k) times, giving the Bartlett lag weights without estimating
    a covariance matrix by lag products.
    """
    if lag < 0 or len(y) <= lag or len(x) != len(y) or np.linalg.matrix_rank(x) != x.shape[1]:
        raise ValueError("invalid regression or HAC lag")
    q, r = np.linalg.qr(x, mode="reduced")
    influence = np.linalg.solve(r, q.T)
    estimates = influence @ y
    scores = influence * (y - x @ estimates)
    width = lag + 1
    sums = np.cumsum(np.pad(scores, ((0, 0), (width, lag))), axis=1)
    windows = sums[:, width:] - sums[:, :-width]
    return estimates, np.sqrt((windows**2).sum(axis=1) / width)


def factor_checks(run: Path, archive: Path, checks: dict[str, Any], output: Path) -> dict[str, Any]:
    saved = json.loads((run / "factor_regression.json").read_bytes())
    if set(saved) != set(checks):
        raise ValueError("missing factor regression or journal")
    dates = _read(run / "core_quality", "daily.csv", ())["date"].tolist()[1:]
    panel = _factor_panel(archive, dates)
    records = []
    errors = []
    for name, models in saved.items():
        if not re.fullmatch(r"[A-Za-z0-9_]+", name) or not (run / name).resolve().is_relative_to(
            run.resolve()
        ):
            raise ValueError("invalid trial name")
        check = checks[name]
        if check["check"] != "PASS" or check["marks"] != "INDEPENDENT_ARCHIVE":
            raise ValueError("unaudited factor journal")
        _sha(run / name / "daily.csv", check["sha256"]["daily.csv"])
        daily = _read(run / name, "daily.csv", ("nav",))
        if daily.date.tolist()[1:] != dates:
            raise ValueError("misaligned factor calendar")
        nav = daily.nav.to_numpy(float)
        y = nav[1:] / np.r_[float(check["initial_cash"]), nav[1:-1]] - 1 - panel[:, 5]
        for label, columns in (
            ("CAPM", ["market"]),
            ("FF5_MOM", ["market", "smb", "hml", "rmw", "cma", "momentum"]),
        ):
            source = models[label]
            if (
                source["observations"] != len(y)
                or source["hac_lags"] != 21
                or source["attribution_only"] is not True
            ):
                raise ValueError("factor settings mismatch")
            indices = [0] if label == "CAPM" else [0, 1, 2, 3, 4, 6]
            x = np.column_stack([np.ones(len(y)), panel[:, indices]])
            coefficients, stderr = qr_bartlett(x, y, 21)
            errors.append(abs(coefficients[0] * 252 - source["annualized_intercept_linear"]))
            for field, b, s in zip(
                ["daily_intercept", *columns], coefficients, stderr, strict=True
            ):
                prior = source["coefficients"][field]
                values = np.array([b, s, b - 1.96 * s, b + 1.96 * s])
                original = np.array([prior["estimate"], prior["se"], *prior["ci95"]])
                errors.extend(abs(values - original))
                records.append(
                    dict(
                        strategy=name,
                        model=label,
                        field=field,
                        observations=len(y),
                        estimate=b,
                        se=s,
                        lower=values[2],
                        upper=values[3],
                    )
                )
    if not np.isfinite(errors).all() or max(errors) > 1e-10:
        raise ValueError("independent factor regression or interval mismatch")
    destination = output / "factor_checks.csv"
    pd.DataFrame(records).to_csv(destination, index=False, mode="x", float_format="%.17g")
    return {
        "files": FACTOR_PINS,
        "models": 2 * len(saved),
        "coefficients": len(records),
        "max_residual": float(max(errors)),
        "sha256": _sha(destination),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("run", "archive", "facts", "audit", "output"):
        parser.add_argument("--" + option, type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    if output.exists() or any(output.is_relative_to(p.resolve()) for p in (args.archive, args.run)):
        raise ValueError("use a new output outside study and archive")
    _sha(args.facts, FACTS)
    checks = json.loads(args.audit.read_bytes())["checks"]
    source = sources(args.archive)
    maps = Histories(json.loads(args.facts.read_bytes()))
    output.mkdir(exist_ok=False)
    results = {}
    for name in BOOKS:
        results[name] = attribution(args.run / name, checks[name], source, maps, output / name)
        print(f"Reconciled {name}", flush=True)
    report = {
        "scope": "DESCRIPTIVE_DEVELOPMENT_ONLY",
        "benchmark": "SPTR",
        "evidence": "HISTORICAL_RECONSTRUCTED",
        "run": args.run.name,
        "audit_sha256": _sha(args.audit),
        "price_sha256": PINS["wide/prices.parquet"],
        "facts_sha256": FACTS,
        "checks": results,
        "factor_checks": factor_checks(args.run, args.archive, checks, output),
        "cutoff": "2025-12-31",
        "completed_at": datetime.now(UTC).isoformat(),
        "limitations": [
            "No ETF look-through or SPTR constituent weights.",
            "Historical asset buckets are not equity market capitalizations.",
            "Source transitions show exposure and cannot identify vendor bias.",
        ],
    }
    with (output / "summary.json").open("x", encoding="utf8") as stream:
        json.dump(report, stream, allow_nan=False, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main()
