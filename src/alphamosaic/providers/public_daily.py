"""Public daily APIs. Parse a complete series from one source, never patch bars across feeds."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Literal

import exchange_calendars as xcals

from alphamosaic.core.contracts import DataQuality, HistoricalBar, SecurityIdentity, utc_now

YAHOO = "Yahoo Finance"
MARKET_HISTORY = "Market History"
MH_BASE = "https://getmarkethistory.com/api/v1"
YAHOO_BASE = "https://query1.finance.yahoo.com"
LICENSE = {
    YAHOO: "Yahoo Finance terms apply. Personal research only. No redistribution grant.",
    MARKET_HISTORY: "Market History public sample. Internal research and backtesting. No raw data redistribution. https://getmarkethistory.com/docs/terms",
}
EXCHANGES = {
    "NMS": "NASDAQ",
    "NGM": "NASDAQ",
    "NCM": "NASDAQ",
    "NYQ": "NYSE",
    "PCX": "NYSEARCA",
    "ASE": "AMEX",
}
FIELDS = ("open", "high", "low", "close", "volume")
Read = Callable[[str], bytes]


@dataclass(frozen=True)
class DailySeries:
    source: str
    url: str
    identity: SecurityIdentity
    bars: list[HistoricalBar]
    basis: Literal["UNKNOWN", "RAW"]


def _series(
    symbol: str,
    start: date,
    end: date,
    exchange: str,
    etf: bool,
    source: str,
    url: str,
    rows: list[tuple[date, dict[str, Any]]],
    basis: Literal["UNKNOWN", "RAW"],
) -> DailySeries:
    if symbol in {"SPY", "QQQM"} and not etf:
        raise ValueError("benchmark type mismatch")
    now = utc_now()
    identity = SecurityIdentity(
        symbol=symbol,
        exchange=exchange,
        currency="USD",
        active=True,
        identity_verified=True,
        security_type="ETF" if etf else "STOCK",
        as_of=now,
        identity_source=source + " current instrument metadata",
    )
    calendar = xcals.get_calendar("XNYS")
    bars: list[HistoricalBar] = []
    for day, values in rows:
        if not start <= day <= end:
            raise ValueError("bar outside requested range")
        if any(isinstance(value, bool) for value in values.values()):
            raise ValueError("boolean is not a financial observation")
        bars.append(
            HistoricalBar(
                symbol=symbol,
                source=source,
                source_url=url,
                session=day,
                observed_at=calendar.session_close(day).to_pydatetime(),
                known_at=now,
                as_of=now,
                currency="USD",
                data_quality=DataQuality.HISTORICAL,
                adjustment_policy=basis,
                provenance={"retrieved_at": now.isoformat(), "pit": "reconstructed at retrieval"},
                license_scope=LICENSE[source],
                **values,
            )
        )
    return DailySeries(source, url, identity, bars, basis)


def yahoo_url(symbol: str, start: date, end: date) -> str:
    def midnight(day: date) -> int:
        return int(datetime.combine(day, time.min, tzinfo=UTC).timestamp())

    ticker = symbol.replace(".", "-")
    return (
        f"{YAHOO_BASE}/v8/finance/chart/{ticker}?interval=1d"
        f"&period1={midnight(start)}&period2={midnight(end + timedelta(days=1))}"
    )


def yahoo_series(read: Read, symbol: str, start: date, end: date) -> DailySeries:
    url = yahoo_url(symbol, start, end)
    chart = json.loads(read(url))["chart"]
    if chart.get("error") or len(chart["result"]) != 1:
        raise ValueError("unexpected chart response")
    data = chart["result"][0]
    meta = data["meta"]
    if (
        meta["symbol"] != symbol.replace(".", "-")
        or meta["currency"] != "USD"
        or meta["exchangeTimezoneName"] != "America/New_York"
        or meta["dataGranularity"] != "1d"
        or meta["instrumentType"] not in {"EQUITY", "ETF"}
    ):
        raise ValueError("instrument identity mismatch")
    exchange = EXCHANGES[meta["exchangeName"]]
    quotes = data["indicators"]["quote"][0]
    stamps = data.get("timestamp", [])
    if stamps and any(len(quotes[field]) != len(stamps) for field in FIELDS):
        raise ValueError("ragged price series")
    rows = [
        (datetime.fromtimestamp(stamp, UTC).date(), {key: quotes[key][i] for key in FIELDS})
        for i, stamp in enumerate(stamps)
    ]
    # The quote block is distinct from adjclose. Do not infer a total-return
    # series or claim a verified corporate-action policy from an undocumented API.
    return _series(
        symbol, start, end, exchange, meta["instrumentType"] == "ETF", YAHOO, url, rows, "UNKNOWN"
    )


def sample_url(symbol: str, start: date | None = None, end: date | None = None) -> str:
    url = f"{MH_BASE}/bars/stocks/us/{symbol}/1d"
    return f"{url}?start={start}&end={end}" if start and end else url


def sample_series(
    read: Read, symbol: str, start: date, end: date, *, dated: bool = False
) -> DailySeries:
    url = sample_url(symbol, start, end) if dated else sample_url(symbol)
    meta = json.loads(read(f"{MH_BASE}/stocks/us/{symbol}"))
    contract = meta["contract"]
    etf = meta["reference"]["type"]["etf"]
    if (
        meta["ticker"] != symbol
        or meta["currency"] != "USD"
        or meta["dataset"] != "stocks/us"
        or contract["status"] != "active"
        or contract["asset_class"] != "us_equity"
        or not isinstance(etf, bool)
    ):
        raise ValueError("unverified US security")
    exchange = "NYSEARCA" if contract["exchange"] == "ARCA" else str(contract["exchange"])
    rows: list[tuple[date, dict[str, Any]]] = []
    instrument_ids: set[int] = set()
    # The default is the latest 100 sessions as traded. The opt-in dated
    # preview is clipped to the last two years and paced by the router.
    for line in read(url).splitlines():
        item = json.loads(line)
        stamp = datetime.fromisoformat(item["timestamp"])
        if stamp.tzinfo is None or item["symbol"] != symbol:
            raise ValueError("bar identity mismatch")
        day = stamp.astimezone(UTC).date()
        if start <= day <= end:
            if item["is_gap"] is not False or item["gap_fill_method"] != 0:
                raise ValueError("gap-filled observation")
            instrument_ids.add(item["symbol_id"])
            rows.append((day, {key: item[key] for key in FIELDS}))
    if len(instrument_ids) > 1:
        raise ValueError("security changed within sample")
    return _series(symbol, start, end, exchange, etf, MARKET_HISTORY, url, rows, "RAW")
