"""Pinned, local-only historical member archive used by packaged research.

The original v0.6 filters are retained for comparability. No look-ahead joins,
download fallbacks or synthetic repairs. The public manifest pins files, not
point-in-time provenance or permission to redistribute prices.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import exchange_calendars as xcals
import numpy as np
import pandas as pd

from alphamosaic.core.contracts import AnnualFiling

INPUTS = Path(__file__).with_name("selection_inputs.json")
if not INPUTS.is_file():
    # Source checkout. Wheels bundle both manifests adjacent to this module.
    INPUTS = Path(__file__).resolve().parents[3] / "scripts" / INPUTS.name
EXTRA = INPUTS.with_name("selection_additional.json")
_PINS = (
    "8e334baeacbf720622294119bb7ef045aaa69ebfd2886c88aae97ff720f059ad",
    "d4767d2c84a0a747c63680a29efb296e8a57e4823946f8d737d9a34079f66389",
)
Progress = Callable[[str], None]
NY = ZoneInfo("America/New_York")
_LOG = logging.getLogger(__name__)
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


def _encode(obj: Any) -> bytes:
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), allow_nan=False, default=str
    ).encode("utf8")


def verify_files(
    root: Path,
    manifest: Path = INPUTS,
    *,
    progress: Progress | None = None,
) -> dict[str, Any]:
    record = json.loads(manifest.read_text("utf8"))
    if manifest in (INPUTS, EXTRA):
        expected = _PINS[int(manifest == EXTRA)]
        if hashlib.sha256(_encode(record)).hexdigest() != expected:
            raise ValueError("archive manifest is inconsistent with this software version")
    base = root.resolve()
    for i, (relative, sha) in enumerate(record["sha256"].items(), start=1):
        if progress is not None and (i == 1 or i % 10 == 0 or i == len(record["sha256"])):
            progress(f"SHA-256 {manifest.name} {i}/{len(record['sha256'])}")
        path = (base / relative).resolve()
        if not path.is_relative_to(base) or Path(relative).is_absolute():
            raise ValueError("invalid study input path")
        if not path.is_file():
            raise ValueError(f"missing archive input: {relative}")
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != sha:
                raise ValueError(f"revised or truncated archive input: {relative}")
    return record


def read_sec(
    root: Path, files: list[str], progress: Progress | None = None
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Reduce one filing quarter at a time. Only original domestic FY comparisons in USD."""
    docs, numbers = [], []
    for name in sorted(files):
        if not name.startswith("sec/financial_statements/sub/"):
            continue
        if progress is not None:
            progress(f"SEC FY 10-K {Path(name).stem}")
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


Mapping = dict[date, dict[str, int]]
Sectors = dict[date, dict[str, str]]
Facts = dict[int, list[dict[str, Any]]]


def read_links(root: Path, files: list[str]) -> tuple[Mapping, Sectors, dict[str, Any]]:
    links = pd.concat(
        [
            pd.read_parquet(root / name, columns=["date", "Symbol", "CIK", "GICS Sector"])
            for name in files
            if name.startswith("wikicik/")
        ],
        ignore_index=True,
    )
    out: Mapping = {}
    sectors: Sectors = {}
    empty, conflicts, invalid = {}, {}, 0
    for day, group in links.groupby("date"):
        if not isinstance(day, date) or day < date(2014, 5, 12):
            continue
        if group.CIK.isna().all():
            # Do not refresh the previous map's age or fill from the future.
            empty[str(day)] = len(group)
            continue
        mapping: dict[str, set[int]] = {}
        labels: dict[str, set[str]] = {}
        for t, cik, sector in zip(group.Symbol, group.CIK, group["GICS Sector"], strict=True):
            ticker = str(t).replace(".", "-").upper().strip()
            if not (
                re.fullmatch("[A-Z][A-Z0-9-]{0,7}", ticker)
                and re.fullmatch("[0-9]{1,10}", str(cik))
                and int(cik) > 0
            ):
                invalid += 1
                continue
            mapping.setdefault(ticker, set()).add(int(cik))
            if isinstance(sector, str) and sector.strip():
                labels.setdefault(ticker, set()).add(sector.strip())
        for name, ciks in mapping.items():
            if len(ciks) > 1:
                conflicts[f"{day}/{name}"] = sorted(ciks)
        out[day] = {s: next(iter(v)) for s, v in mapping.items() if len(v) == 1}
        sectors[day] = {
            s: next(iter(v)) for s, v in labels.items() if s in out[day] and len(v) == 1
        }
    return out, sectors, {"empty_dates": empty, "conflicts": conflicts, "invalid_rows": invalid}


def _display(ticker: str, day: date) -> str:
    if ticker == "DD" and day < date(2019, 6, 1):
        return "DWDP"
    if ticker == "RTX" and day < date(2020, 4, 3):
        return "UTX"
    return re.sub(r"-[0-9]{6}$", "", ticker)


@dataclass
class Panel:
    days: pd.DatetimeIndex
    symbols: list[str]
    prices: np.ndarray
    tradable: np.ndarray
    member: np.ndarray
    filings: Facts
    links: Mapping
    spy: np.ndarray
    dollar_volume: np.ndarray = field(default_factory=lambda: np.empty((0, 0)))
    volume: np.ndarray = field(default_factory=lambda: np.empty((0, 0)))
    close: np.ndarray = field(default_factory=lambda: np.empty((0, 0)))
    spy_dollar_volume: np.ndarray = field(default_factory=lambda: np.empty(0))
    digest: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    industry: Sectors = field(default_factory=dict)
    open: np.ndarray = field(default_factory=lambda: np.empty((0, 0)))
    stock_splits: np.ndarray = field(default_factory=lambda: np.empty((0, 0)))
    dividends: np.ndarray = field(default_factory=lambda: np.empty((0, 0)))
    source: np.ndarray = field(default_factory=lambda: np.empty((0, 0)))
    spy_open: np.ndarray = field(default_factory=lambda: np.empty(0))
    spy_close: np.ndarray = field(default_factory=lambda: np.empty(0))
    spy_dividends: np.ndarray = field(default_factory=lambda: np.empty(0))
    spy_stock_splits: np.ndarray = field(default_factory=lambda: np.empty(0))

    def date_at(self, index: int) -> date:
        if not 0 <= index < len(self.days):
            raise IndexError("archive session outside available history")
        return date.fromisoformat(str(self.days[index])[:10])

    def origin(self, index: int) -> date:
        day = self.date_at(index)
        origin = max((d for d in self.links if d < day), default=None)
        if origin is None or (day - origin).days > 45:
            raise ValueError(f"missing or stale CIK map on {day}")
        return origin

    def identities(self, index: int, pool: str = "sp500") -> dict[str, int]:
        day = self.date_at(index)
        if pool == "dow":
            return dow_members(day.isoformat())
        if pool != "sp500":
            raise ValueError("invalid archive universe")
        names = self.links[self.origin(index)]
        out: dict[str, int] = {}
        for i in np.flatnonzero(self.member[index]):
            ticker = self.symbols[i]
            cik = names.get(_display(ticker, day))
            expected = DOW_CIK.get(ticker)
            if ticker == "DIS" and day >= date(2019, 3, 20):
                expected = 1744489
            if cik is not None and cik > 0 and (expected is None or cik == expected):
                out[ticker] = cik
        return out

    def identity_conflicts(self, index: int, sessions: int = 126) -> set[str]:
        """Detect CIK switches within the lookback without using a future crosswalk.

        This is a conservative screen. A legal reorganization can also change CIK.
        The prior map carried into the first session counts only while still fresh.
        """
        if sessions <= 0 or index < sessions - 1:
            raise ValueError("insufficient history for identity window")
        first = index - sessions + 1
        left, right = self.date_at(first), self.date_at(index)
        observed = self.identities(index)
        conflicts: set[str] = set()
        previous = max((d for d in self.links if d < left), default=None)
        origins = [d for d in self.links if left <= d < right]
        if previous is not None and (left - previous).days <= 45:
            origins.append(previous)
        for release in origins:
            effective = max(first, int(self.days.searchsorted(release.isoformat(), side="right")))
            if effective > index:
                continue
            day = self.date_at(effective)
            names = self.links[release]
            for ticker, cik in observed.items():
                earlier = names.get(_display(ticker, day))
                if earlier is not None and earlier != cik:
                    conflicts.add(ticker)
        return conflicts

    def sectors(self, index: int) -> dict[str, str]:
        day = self.date_at(index)
        labels = self.industry.get(self.origin(index), {})
        return {
            s: labels[_display(s, day)]
            for s in self.identities(index)
            if _display(s, day) in labels
        }

    def reports(self, index: int, pool: str = "sp500") -> list[AnnualFiling]:
        day = self.date_at(index)
        return [
            AnnualFiling(symbol=s, **row)
            for s, cik in self.identities(index, pool).items()
            for row in self.filings.get(cik, [])
            if 0 < (day - row["filed"]).days <= 460
        ]

    def eligible(self, index: int) -> dict[str, AnnualFiling]:
        """One visible original 10-K per security, prior to share class/price filters."""
        day = self.date_at(index)
        cutoff = xcals.get_calendar("XNYS").session_close(day).to_pydatetime()
        by_symbol: dict[str, list[AnnualFiling]] = {}
        for report in self.reports(index):
            if report.known_at <= cutoff and (day - report.period).days <= 550:
                by_symbol.setdefault(report.symbol, []).append(report)
        visible = {}
        for s, group in by_symbol.items():
            latest = max(r.period for r in group)
            matches = [r for r in group if r.period == latest]
            if len(matches) == 1 and len({r.cik for r in group}) == 1:
                visible[s] = matches[0]
        return visible


# Cache files contain only reduced issuer maps and financial statement rows.
# Re-verify the original sources on each run and never deserialize executable data.
# Pin normalized content separately so replacing local cache and metadata cannot
# substitute other filings for those in the original archive.
_FACTS_PINS = (
    "66e8131560256b839c12425752cdfcb9bea1c129c8510e811db10168a0e275bb",
    "e08762ef0bb4bb459efdb50f5e5e73c9dd4dd68501edb38180147741f22b83ba",
)
_SCHEMA = "member-archive-v1"


def _from_cache(data: bytes) -> tuple[Mapping, Sectors, Facts, dict[str, Any]]:
    payload = json.loads(data)
    links = {date.fromisoformat(k): v for k, v in payload["links"].items()}
    sectors = {date.fromisoformat(k): v for k, v in payload["sectors"].items()}
    facts = {int(k): v for k, v in payload["filings"].items()}
    for group in facts.values():
        for row in group:
            for key in ("period", "prior_period", "filed"):
                row[key] = date.fromisoformat(row[key])
            for key in ("accepted_at", "retrieved_at"):
                row[key] = datetime.fromisoformat(row[key])
    return links, sectors, facts, payload["maps"]


def _to_cache(links: Mapping, sectors: Sectors, facts: Facts, maps: dict) -> bytes:
    return _encode(
        {
            "links": {str(k): v for k, v in links.items()},
            "sectors": {str(k): v for k, v in sectors.items()},
            "filings": {str(k): sorted(v, key=lambda r: r["accession"]) for k, v in facts.items()},
            "maps": maps,
        }
    )


def _read_cache(path: Path, expected: str) -> bytes | None:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 32_000_000:
        return None
    data = path.read_bytes()
    return data if hashlib.sha256(data).hexdigest() == expected else None


def _joined(
    records: list[tuple[Path, dict[str, Any]]],
    progress: Progress | None,
) -> tuple[Mapping, Sectors, Facts, dict[str, Any]]:
    links: Mapping = {}
    sectors: Sectors = {}
    maps: dict[str, Any] = {}
    facts: Facts = {}
    seen = set()
    for folder, manifest in records:
        ids, industries, diagnostics = read_links(folder, list(manifest["sha256"]))
        if set(links) & set(ids):
            raise ValueError("overlapping archive snapshots")
        links.update(ids)
        sectors.update(industries)
        maps["primary" if not maps else "extension"] = diagnostics
    ciks = set(DOW_CIK.values()) | {1744489} | {i for row in links.values() for i in row.values()}
    for folder, manifest in records:
        docs, numbers = read_sec(folder, list(manifest["sha256"]), progress)
        if seen.intersection(docs.adsh):
            raise ValueError("duplicate filing between archive releases")
        seen.update(docs.adsh)
        rows = filing_rows(docs, numbers, ciks, datetime.fromisoformat(manifest["retrieved_at"]))
        for cik, group in rows.items():
            facts.setdefault(cik, []).extend(group)
    return links, sectors, facts, maps


def read_panel(
    root: Path,
    *,
    extension: bool = False,
    cache: Path | None = None,
    progress: Progress | None = None,
) -> Panel:
    """Load the verified panel for this edition. Cache writes never modify the archive."""
    root = Path(root).resolve()
    records = [(root, verify_files(root, progress=progress))]
    if extension:
        additional = (root / "additional").resolve()
        if not additional.is_relative_to(root):
            raise ValueError("archive extension outside source directory")
        records.append((additional, verify_files(additional, EXTRA, progress=progress)))
    digest = hashlib.sha256(_encode([_SCHEMA, *_PINS[: len(records)]])).hexdigest()
    expected = _FACTS_PINS[int(extension)]
    path = None
    data = None
    status = "DISABLED"
    if cache is not None:
        cache = Path(cache).resolve()
        if cache.is_relative_to(root):
            raise ValueError("cache must be outside the read-only archive")
        path = cache / f"{digest}.json"
        data = _read_cache(path, expected)
        status = "HIT" if data is not None else "MISS"
        if data is None and (path.exists() or path.is_symlink()):
            status = "CORRUPT_CACHE_BYPASSED"
            _LOG.warning("Ignoring corrupt archive cache. Original files verified.")
    if data is None:
        data = _to_cache(*_joined(records, progress))
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError("reduced archive differs from pinned filings or issuer maps")
        if path is not None and status == "MISS":
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                with path.open("xb") as stream:
                    stream.write(data)
            except FileExistsError:
                # A concurrent reader can always reconstruct from the verified inputs.
                status = "CONCURRENT_WRITE_BYPASSED"
    if progress is not None:
        progress("XNYS prices, trading gaps and effective constituents")
    links, sectors, facts, maps = _from_cache(data)
    panel = assemble(root, links, facts, extension=extension)
    panel.industry = sectors
    panel.digest = digest
    panel.metadata.update(
        {
            "digest": digest,
            "schema": _SCHEMA,
            "sources": records[0][1]["sources"],
            "archive_files": sum(len(m["sha256"]) for _, m in records),
            "manifest_sha256_canonical": list(_PINS[: len(records)]),
            "retrieved_at": [m["retrieved_at"] for _, m in records],
            "cache": status,
            "facts_sha256": hashlib.sha256(data).hexdigest(),
            "issuer_maps": len(links),
            "issuer_diagnostics": maps,
            "annual_filings": sum(len(group) for group in facts.values()),
            "issuers": len(facts),
            "start": str(panel.date_at(0)),
            "end": str(panel.date_at(len(panel.days) - 1)),
            "sessions": len(panel.days),
            "member_days": int(panel.member.sum()),
            "missing_member_days": int((panel.member & ~np.isfinite(panel.prices)).sum()),
            "untradable_member_days": int((panel.member & ~panel.tradable).sum()),
            "missing_member_opens": int((panel.member & ~np.isfinite(panel.open)).sum()),
            "missing_member_volumes": int((panel.member & ~np.isfinite(panel.volume)).sum()),
            "currency": "USD_ASSUMED_FROM_US_UNIVERSE",
            "status": "HISTORICAL_RECONSTRUCTED",
            "point_in_time": "NOT_VERIFIED",
            "next_open": "BLOCKED_MIXED_SPLIT_BASIS_AND_NO_PAYMENT_DATES",
            "valuation": "ADJ_CLOSE_TOTAL_RETURN_PROXY_NO_ADDITIONAL_DIVIDENDS",
            "liquidity": "SOURCE_CLOSE_TIMES_VOLUME_PROXY",
            "benchmark": "SPY_ADJUSTED_CLOSE",
        }
    )
    return panel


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
        columns=[
            "date",
            "ticker",
            "adj_close",
            "volume",
            "source",
            "open",
            "close",
            "dividends",
            "stock_splits",
        ],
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

    if frame.source.isna().any() or (~np.isfinite(frame.close) | (frame.close <= 0)).any():
        raise ValueError("invalid source or close")
    if (frame.volume.dropna() < 0).any() or not np.isfinite(frame.volume.dropna()).all():
        raise ValueError("invalid volume")
    # Prices have a common adjusted-return interpretation but mixed raw price
    # bases. Never apply splits, dividends or other cash flows to prices again.
    idx = days.get_indexer(frame.date)
    col = pd.Index([*symbols, "SPY"]).get_indexer(frame.ticker)
    if (idx < 0).any() or (col < 0).any():
        raise ValueError("unexpected quote date or symbol")
    shape = (len(days), len(symbols) + 1)

    def extract(field_name: str) -> tuple[np.ndarray, np.ndarray]:
        matrix = np.full(shape, np.nan)
        matrix[idx, col] = frame[field_name].to_numpy(dtype=float)
        return matrix[:, :-1], matrix[:, -1]

    raw_close, spy_close = extract("close")
    raw_open, spy_open = extract("open")
    volume, spy_volume = extract("volume")
    prices, spy = extract("adj_close")
    dividends, spy_div = extract("dividends")
    splits, spy_split = extract("stock_splits")
    codes, names = pd.factorize(frame.source, sort=True)
    sources = np.full(shape, -1, dtype=np.int16)
    sources[idx, col] = codes
    trade = np.zeros(shape, dtype=bool)
    trade[idx, col] = (frame.volume > 0) & ~frame.source.str.contains("carried")
    if not np.isfinite(spy).all() or not trade[:, -1].all():
        raise ValueError("missing or untradable benchmark mark")
    trades = trade[:, :-1]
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

    dollar_volume = np.where(trades, raw_close * volume, np.nan)
    return Panel(
        days,
        symbols,
        prices,
        trades,
        member,
        facts,
        links,
        spy,
        dollar_volume=dollar_volume,
        volume=volume,
        close=raw_close,
        open=raw_open,
        spy_dollar_volume=spy_close * spy_volume,
        dividends=dividends,
        stock_splits=splits,
        source=sources[:, :-1],
        spy_open=spy_open,
        spy_close=spy_close,
        spy_dividends=spy_div,
        spy_stock_splits=spy_split,
        metadata={
            "source_codes": list(names),
            "missing_source_code": -1,
            "source_member_days": {
                str(n): int(((sources[:, :-1] == k) & member).sum()) for k, n in enumerate(names)
            },
            "spy_source_codes": sorted(set(sources[:, -1].tolist())),
        },
    )
