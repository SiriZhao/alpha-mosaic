"""Offline selection study inputs. Original observations remain local and are never published."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import exchange_calendars as xcals
import numpy as np
import pandas as pd

from alphamosaic.core.contracts import AnnualFiling

INPUTS = Path(__file__).with_name("selection_inputs.json")
NY = ZoneInfo("America/New_York")
# Price archive labels identify securities, not necessarily their historical display ticker.
# DD-201708 is the predecessor. The DD row beginning Sep 2017 was DWDP. RTX was UTX.
DOW_CIK = {
    "AAPL": 320193,
    "AMGN": 318154,
    "AMZN": 1018724,
    "AXP": 4962,
    "BA": 12927,
    "CAT": 18230,
    "CRM": 1108524,
    "CSCO": 858877,
    "CVX": 93410,
    "DD-201708": 30554,
    "DD": 1666700,
    "DIS": 1001039,
    "DOW": 1751788,
    "GE": 40545,
    "GS": 886982,
    "HD": 354950,
    "HON": 773840,
    "IBM": 51143,
    "INTC": 50863,
    "JNJ": 200406,
    "JPM": 19617,
    "KO": 21344,
    "MCD": 63908,
    "MMM": 66740,
    "MRK": 310158,
    "MSFT": 789019,
    "NKE": 320187,
    "NVDA": 1045810,
    "PFE": 78003,
    "PG": 80424,
    "RTX": 101829,
    "SHW": 89800,
    "T": 732717,
    "TRV": 86312,
    "UNH": 731766,
    "V": 1403161,
    "VZ": 732712,
    "WBA": 1618921,
    "WMT": 104169,
    "XOM": 34088,
}
CHANGES = (
    ("2015-03-19", "T", "AAPL"),
    ("2017-09-01", "DD-201708", "DD"),
    ("2018-06-26", "GE", "WBA"),
    ("2019-04-02", "DD", "DOW"),
    ("2020-08-31", "RTX", "HON"),
    ("2020-08-31", "PFE", "AMGN"),
    ("2020-08-31", "XOM", "CRM"),
    ("2024-02-26", "WBA", "AMZN"),
    ("2024-11-08", "INTC", "NVDA"),
    ("2024-11-08", "DOW", "SHW"),
)


def dow_members(day: str) -> dict[str, int]:
    now = {s: c for s, c in DOW_CIK.items() if s not in {add for _, _, add in CHANGES}}
    for effective, remove, add in CHANGES:
        if effective <= day:
            del now[remove]
            now[add] = DOW_CIK[add]
    if day >= "2019-03-20":
        now["DIS"] = 1744489
    if len(now) != 30:
        raise ValueError("invalid Dow roster")
    return now


def verify_files(root: Path, manifest: Path = INPUTS) -> dict[str, Any]:
    record = json.loads(manifest.read_text("utf-8"))
    for relative, sha in record["sha256"].items():
        path = (root / relative).resolve()
        if not path.is_relative_to(root.resolve()):
            raise ValueError("invalid study input path")
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != sha:
            raise ValueError(f"missing or revised input: {relative}")
    return record


def read_sec(root: Path, files: list[str]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Reduce one filing quarter at a time. Only original domestic FY comparisons in USD."""
    docs, numbers = [], []
    for name in sorted(files):
        if not name.startswith("sec/financial_statements/sub/"):
            continue
        column = ["adsh", "cik", "period", "filed", "accepted", "form", "fp"]
        sub = pd.read_parquet(root / name, columns=column)
        sub = sub[(sub.form == "10-K") & (sub.fp == "FY")]
        num = pd.read_parquet(
            root / name.replace("/sub/", "/num/"),
            columns=[
                "adsh",
                "tag",
                "version",
                "ddate",
                "qtrs",
                "uom",
                "segments",
                "coreg",
                "value",
            ],
            filters=[
                ("tag", "in", ["NetIncomeLoss", "Assets"]),
                ("adsh", "in", list(sub.adsh)),
                ("qtrs", "in", ["4", "0"]),
                ("uom", "=", "USD"),
            ],
        )
        docs.append(sub)
        numbers.append(
            num[(num.segments == "") & (num.coreg == "") & num.version.str.startswith("us-gaap/")]
        )
    return pd.concat(docs, ignore_index=True), pd.concat(numbers, ignore_index=True)


def filing_rows(
    sub: pd.DataFrame,
    num: pd.DataFrame,
    ciks: set[int],
    retrieved: datetime,
) -> dict[int, list[dict[str, Any]]]:
    """Join on accession and period. Conflicting duplicate values invalidate that period."""
    docs = sub.loc[
        sub.cik.isin({str(cik) for cik in ciks}) & (sub.form == "10-K") & (sub.fp == "FY")
    ]
    if docs.adsh.duplicated().any():
        raise ValueError("duplicate SEC accession")
    amounts = num.loc[
        num.adsh.isin(docs.adsh)
        & num.uom.eq("USD")
        & num.segments.eq("")
        & num.coreg.eq("")
        & num.version.str.startswith("us-gaap/")
    ]
    values: dict[str, dict[tuple[str, date], set[float]]] = {}
    for r in amounts.itertuples(index=False):
        if (r.tag, r.qtrs) not in {("Assets", "0"), ("NetIncomeLoss", "4")}:
            continue
        try:
            amount = float(r.value)
            when = date.fromisoformat(r.ddate)
        except (TypeError, ValueError, OverflowError):
            continue
        if np.isfinite(amount):
            values.setdefault(r.adsh, {}).setdefault((r.tag, when), set()).add(amount)
    records: dict[int, list[dict[str, Any]]] = {}
    for r in docs.itertuples(index=False):
        try:
            filed, end = date.fromisoformat(r.filed), date.fromisoformat(r.period)
            accepted = datetime.fromisoformat(r.accepted).replace(tzinfo=NY).astimezone(UTC)
            data = values[r.adsh]
            (assets,) = data["Assets", end]
            (income,) = data["NetIncomeLoss", end]
            (prior,) = [
                d for tag, d in data if tag == "NetIncomeLoss" and 350 <= (end - d).days <= 380
            ]
            (previous,) = data["NetIncomeLoss", prior]
            if not (
                assets > 0
                and end <= accepted.astimezone(NY).date() <= filed
                and 0 <= (filed - end).days <= 460
            ):
                continue
            record = dict(
                cik=int(r.cik),
                accession=r.adsh,
                period=end,
                prior_period=prior,
                filed=filed,
                accepted_at=accepted,
                retrieved_at=retrieved,
                assets=assets,
                income=income,
                prior_income=previous,
                source="SEC_FSDS",
            )
            records.setdefault(int(r.cik), []).append(record)
        except (KeyError, ValueError, TypeError):
            continue
    return records


def read_links(root: Path, files: list[str]) -> dict[date, dict[str, int]]:
    links = pd.concat(
        [
            pd.read_parquet(root / name, columns=["date", "Symbol", "CIK"])
            for name in files
            if name.startswith("wikicik/")
        ],
        ignore_index=True,
    )
    out = {}
    for day, group in links.groupby("date"):
        if not isinstance(day, date) or day < date(2014, 5, 12):
            continue
        if group.CIK.isna().all():
            # A release with no identifier observations does not update the last
            # known issuer map. Its original age and the 45-day expiry still apply.
            logging.getLogger(__name__).warning(
                "No CIK observations on %s (%d rows)", day, len(group)
            )
            continue
        mapping: dict[str, set[int]] = {}
        for t, cik in zip(group.Symbol, group.CIK, strict=True):
            ticker = str(t).replace(".", "-").upper().strip()
            if re.fullmatch("[A-Z][A-Z0-9-]{0,7}", ticker) and re.fullmatch(
                "[0-9]{1,10}", str(cik)
            ):
                mapping.setdefault(ticker, set()).add(int(cik))
        out[day] = {s: next(iter(v)) for s, v in mapping.items() if len(v) == 1 and 0 not in v}
    return out


@dataclass
class Panel:
    days: pd.DatetimeIndex
    symbols: list[str]
    prices: np.ndarray
    tradable: np.ndarray
    member: np.ndarray
    filings: dict[int, list[dict[str, Any]]]
    links: dict[date, dict[str, int]]
    spy: np.ndarray

    def date_at(self, index: int) -> date:
        return date.fromisoformat(str(self.days[index])[:10])

    def identities(self, index: int, pool: str) -> dict[str, int]:
        day = self.date_at(index)
        if pool == "dow":
            return dow_members(day.isoformat())
        # A snapshot can first inform the next day's close. Do not use a future ticker list.
        origin = max((d for d in self.links if d < day), default=None)
        if origin is None or (day - origin).days > 45:
            raise ValueError("stale CIK map")
        names = self.links[origin]
        out: dict[str, int] = {}
        for i in np.flatnonzero(self.member[index]):
            ticker = self.symbols[i]
            display = re.sub(r"-[0-9]{6}$", "", ticker)
            if ticker == "DD" and day < date(2019, 6, 1):
                display = "DWDP"
            if ticker == "RTX" and day < date(2020, 4, 3):
                display = "UTX"
            cik = names.get(display)
            if ticker in DOW_CIK and cik != DOW_CIK[ticker]:
                if ticker != "DIS" or cik != 1744489:
                    continue
            if ticker == "DIS" and day >= date(2019, 3, 20) and cik != 1744489:
                continue
            if cik is not None:
                out[ticker] = cik
        return out

    def reports(self, index: int, pool: str) -> list[AnnualFiling]:
        day = self.date_at(index)
        return [
            AnnualFiling(symbol=s, **row)
            for s, cik in self.identities(index, pool).items()
            for row in self.filings.get(cik, [])
            if 0 < (day - row["filed"]).days <= 460
        ]


def read_panel(root: Path, *, extension: bool = False) -> Panel:
    manifest = verify_files(root)
    files = list(manifest["sha256"])
    links = read_links(root, files)
    sub, num = read_sec(root, files)
    if extension:
        folder = root / "additional"
        extra = verify_files(folder, INPUTS.with_name("selection_additional.json"))
        extra_files = list(extra["sha256"])
        links.update(read_links(folder, extra_files))
        docs, amounts = read_sec(folder, extra_files)
        sub = pd.concat([sub, docs], ignore_index=True)
        num = pd.concat([num, amounts], ignore_index=True)
        manifest = extra
    ciks = set(DOW_CIK.values()) | {1744489} | {i for row in links.values() for i in row.values()}
    facts = filing_rows(sub, num, ciks, datetime.fromisoformat(manifest["retrieved_at"]))
    return assemble(root, links, facts, extension=extension)


def assemble(root: Path, links: dict, facts: dict, *, extension: bool = False) -> Panel:
    wide = root / "wide"
    end_date = "2026-09-30" if extension else "2025-12-31"
    days = xcals.get_calendar("XNYS").sessions_in_range("2014-01-02", end_date).tz_localize(None)
    intervals = pd.read_parquet(wide / "membership_intervals.parquet")
    intervals = pd.DataFrame(
        intervals[
            (intervals.start <= days[-1]) & (intervals.end.isna() | (intervals.end > days[0]))
        ]
    )
    symbols = sorted(set(intervals.ticker) | set(DOW_CIK))
    if not pd.read_csv(wide / "recycled_tickers.csv").empty:
        raise ValueError("review recycled securities before use")
    member = np.zeros((len(days), len(symbols)), dtype=bool)
    for t, start, end in intervals[["ticker", "start", "end"]].itertuples(index=False, name=None):
        i = symbols.index(t)
        first = days.searchsorted(start)
        last = len(days) if pd.isna(end) else days.searchsorted(end)
        if member[first:last, i].any():
            raise ValueError("overlapping memberships")
        member[first:last, i] = True
    # The second file is a sequence of effective snapshots, not an observation
    # for every session. Reconstruct the live set and compare every member-day.
    rows = pd.read_parquet(wide / "members.parquet")
    earliest = rows.loc[rows.date <= days[0], "date"].max()
    rows = pd.DataFrame(rows[rows.date.between(earliest, days[-1])])
    dates = pd.DatetimeIndex(sorted(rows.date.unique()))
    ii, jj = dates.get_indexer(rows.date), pd.Index(symbols).get_indexer(rows.ticker)
    if rows.duplicated(["ticker", "date"]).any() or (ii < 0).any() or (jj < 0).any():
        raise ValueError("invalid effective member list")
    snapshots = np.zeros((len(dates), len(symbols)), dtype=bool)
    snapshots[ii, jj] = True
    take = dates.get_indexer(days, method="ffill")
    if (take < 0).any() or not np.array_equal(member, snapshots[take]):
        raise ValueError("intervals disagree with effective memberships")
    frame = pd.read_parquet(
        wide / "prices.parquet",
        columns=["date", "ticker", "adj_close", "volume", "source"],
        filters=[
            ("date", ">=", datetime(2014, 1, 1)),
            ("date", "<=", datetime.fromisoformat(end_date)),
        ],
    )
    frame = frame.loc[frame.ticker.isin([*symbols, "SPY"])]
    if set(frame.date) != set(days) or frame.duplicated(["date", "ticker"]).any():
        raise ValueError("unmatched calendar or duplicate prices")
    if not np.isfinite(frame.adj_close).all() or (frame.adj_close <= 0).any():
        raise ValueError("invalid adjusted close")
    frame = frame.assign(trade=(frame.volume > 0) & ~frame.source.str.contains("carried"))
    levels = frame.pivot(index="date", columns="ticker", values="adj_close").reindex(days)
    spy = levels["SPY"].to_numpy(float)
    prices = levels[symbols].to_numpy(float)
    if not np.isfinite(spy).all():
        raise ValueError("missing benchmark mark")
    trades = (
        frame.pivot(index="date", columns="ticker", values="trade")
        .reindex(index=days, columns=symbols)
        .eq(True)
        .to_numpy(bool)
    )
    for t, d in pd.read_csv(wide / "no_trade_days.csv")[["ticker", "date"]].itertuples(
        index=False, name=None
    ):
        if t in symbols and pd.Timestamp(d) in days:
            trades[days.get_loc(pd.Timestamp(d)), symbols.index(t)] = False
    for t, removal, previous, following in pd.read_csv(wide / "exit_gaps.csv")[
        ["ticker", "removed", "last_trade", "next_trade"]
    ].itertuples(index=False, name=None):
        if t in symbols and pd.Timestamp(removal) in days:
            trades[(days > previous) & (days < following), symbols.index(t)] = False
    return Panel(days, symbols, prices, trades, member, facts, links, spy)
