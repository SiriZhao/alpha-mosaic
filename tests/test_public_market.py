"""Offline protocol and quality tests plus an explicitly opt-in live acceptance run."""

import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from alphamosaic.core.contracts import Status, utc_now
from alphamosaic.data.validation import completed_session, validate_batch
from alphamosaic.providers import market
from alphamosaic.providers.market import MarketDataProvider
from alphamosaic.providers.openbb import OpenBBDataProvider
from alphamosaic.providers.public_daily import MARKET_HISTORY, YAHOO
from alphamosaic.providers.sec_edgar import SecEdgarAdapter

START = date(2025, 2, 10)
END = date(2025, 2, 12)


def _chart():
    return {
        "meta": {
            "symbol": "AAA",
            "exchangeName": "NMS",
            "currency": "USD",
            "instrumentType": "EQUITY",
            "exchangeTimezoneName": "America/New_York",
            "dataGranularity": "1d",
        },
        "timestamp": [
            int(datetime(2025, 2, day, 14, 30, tzinfo=UTC).timestamp()) for day in (10, 11, 12)
        ],
        "indicators": {
            "quote": [
                {
                    "open": [10] * 3,
                    "high": [11] * 3,
                    "low": [9] * 3,
                    "close": [10, 10.5, 10.2],
                    "volume": [500] * 3,
                }
            ],
            "adjclose": [{"adjclose": [20] * 3}],
        },
    }


def _fixture_stream(monkeypatch, *responses):
    calls = []
    queue = iter(responses)

    @contextmanager
    def stream(method, url, **kwargs):
        assert method == "GET" and kwargs["timeout"] > 0 and kwargs["follow_redirects"] is False
        calls.append(url)
        item = next(queue)
        if isinstance(item, Exception):
            raise item
        if isinstance(item, httpx.Response):
            yield item
        elif isinstance(item, int):
            yield httpx.Response(item)
        elif isinstance(item, bytes):
            yield httpx.Response(200, content=item)
        else:
            yield httpx.Response(200, json=item)

    monkeypatch.setattr(httpx, "stream", stream)
    return calls


def _yahoo(chart=None):
    return {"chart": {"result": [chart or _chart()], "error": None}}


def _sample():
    meta = {
        "dataset": "stocks/us",
        "currency": "USD",
        "ticker": "AAA",
        "contract": {"asset_class": "us_equity", "status": "active", "exchange": "NASDAQ"},
        "reference": {"type": {"etf": False}},
    }
    rows = [
        {
            "timestamp": f"2025-02-{day}T05:00:00Z",
            "symbol": "AAA",
            "symbol_id": 1,
            "is_gap": False,
            "gap_fill_method": 0,
            "open": 30,
            "high": 32,
            "low": 29,
            "close": 31,
            "volume": 700,
        }
        for day in (11, 12)
    ]
    return meta, rows


def _ndjson(rows):
    return b"\n".join(json.dumps(row).encode() for row in rows)


def test_failover_retains_failed_source_never_blends_series(tmp_path, monkeypatch):
    meta, rows = _sample()
    calls = _fixture_stream(monkeypatch, httpx.ReadTimeout("private content"), meta, _ndjson(rows))
    provider = MarketDataProvider(tmp_path, source="auto")
    assert provider.health().status == Status.PARTIAL
    result = provider.history("AAA", START, END)
    assert result.status == Status.OK
    assert len(calls) == 3 and all(
        bar.close == 31 and bar.source == MARKET_HISTORY for bar in result.bars
    )
    assert [e.status for e in result.evidence] == [Status.OK, Status.TIMEOUT]
    assert result.evidence[0].provenance["missing_leading_sessions"] == "1"
    assert result.evidence[1].source == YAHOO and "private content" not in result.model_dump_json()
    assert provider.health().connected
    repeated = MarketDataProvider(tmp_path, source="auto").history("AAA", START, END)
    assert (
        repeated.bars == result.bars
        and repeated.evidence[0].known_at == result.evidence[0].known_at
    )
    assert repeated.evidence[0].provenance["cache"] == "HIT"
    assert repeated.evidence[1] == result.evidence[1] and len(calls) == 3


def test_retries_rate_limit_cooldown_and_recovery(tmp_path, monkeypatch):
    calls = _fixture_stream(monkeypatch, 503, _yahoo(), 429, _yahoo())
    provider = MarketDataProvider(tmp_path, cache_ttl=0, source="yahoo")
    assert provider.history("aaa", START, END).status == Status.OK
    assert provider.history("AAA", START, END).status == Status.RATE_LIMITED
    assert provider.history("AAA", START, END).status == Status.RATE_LIMITED
    assert len(calls) == 3
    provider._cooldown.clear()
    assert provider.history("AAA", START, END).status == Status.OK
    assert len(calls) == 4


@pytest.mark.parametrize(
    "issue",
    [
        "symbol",
        "currency",
        "exchangeName",
        "duplicate",
        "ragged",
        "ohlc",
        "future",
        "stale",
        "missing",
        "boolean",
    ],
)
def test_invalid_price_identity_and_date_rejection(issue, tmp_path, monkeypatch):
    chart = _chart()
    quote = chart["indicators"]["quote"][0]
    if issue in chart["meta"]:
        chart["meta"][issue] = "BAD"
    elif issue == "duplicate":
        chart["timestamp"][1] = chart["timestamp"][0]
    elif issue == "ragged":
        quote["open"].pop()
    elif issue == "ohlc":
        quote["high"][1] = 5
    elif issue == "future":
        chart["timestamp"][-1] += 86400
    elif issue == "stale":
        chart["timestamp"].pop()
        for column in quote.values():
            column.pop()
    elif issue == "missing":
        chart["timestamp"].pop(1)
        for column in quote.values():
            column.pop(1)
    else:
        quote["volume"][0] = True
    _fixture_stream(monkeypatch, _yahoo(chart))
    provider = MarketDataProvider(tmp_path, source="yahoo")
    result = provider.history("AAA", START, END)
    assert not result.bars and not provider.health().data_validated
    assert result.status == (Status.STALE if issue == "stale" else Status.INVALID_DATA)
    assert not provider.cache.exists()


def test_previews_cannot_fill_gaps_or_change_security(tmp_path, monkeypatch):
    meta, rows = _sample()
    rows[0]["is_gap"] = True
    bad_gap = _ndjson(rows)
    rows[0]["is_gap"] = False
    rows[0]["symbol_id"] = 2
    _fixture_stream(monkeypatch, meta, bad_gap, meta, _ndjson(rows))
    provider = MarketDataProvider(tmp_path, source="market_history")
    for _ in range(2):
        result = provider.history("AAA", START, END)
        assert result.status == Status.INVALID_DATA and not result.bars


def test_no_substitute_after_all_sources_fail(tmp_path, monkeypatch):
    calls = _fixture_stream(monkeypatch, 404, httpx.ConnectError("secret"))
    result = MarketDataProvider(tmp_path, source="auto").history("AAA", START, END)
    assert not result.bars and result.status == Status.EMPTY and len(calls) == 2
    assert [e.status for e in result.evidence] == [Status.EMPTY, Status.NETWORK_ERROR]
    assert "secret" not in result.model_dump_json()


def test_cache_isolation_concurrency_expiry_corruption_and_quality(tmp_path, monkeypatch):
    calls = _fixture_stream(monkeypatch, *[_yahoo() for _ in range(5)])
    monkeypatch.delenv("ALPHAMOSAIC_SEC_USER_AGENT", raising=False)
    provider = MarketDataProvider(tmp_path, source="yahoo", fundamentals=True)
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(lambda _: provider.history("AAA", START, END), range(8)))
    assert len(calls) == 1 and all(batch.bars == results[0].bars for batch in results)
    assert all("MISSING_FUNDAMENTALS" in batch.evidence[0].diagnostics[-1] for batch in results)
    assert results[0].bars[-1].close == 10.2
    path = next(provider.cache.glob("*.json"))
    path.write_text("truncated")
    assert provider.history("AAA", START, END).evidence[0].provenance["cache"] == "REJECTED"
    for change in ("expired", "fixture"):
        value = json.loads(json.loads(path.read_text())["payload"])
        if change == "expired":
            value["stored_at"] = (utc_now() - timedelta(days=1)).isoformat()
        else:
            value["value"]["bars"][0]["data_quality"] = "FIXTURE"
        data = json.dumps(value)
        path.write_text(
            json.dumps({"payload": data, "sha256": hashlib.sha256(data.encode()).hexdigest()})
        )
        restored = provider.history("AAA", START, END)
        assert restored.evidence[0].provenance["cache"] == (
            "EXPIRED" if change == "expired" else "REJECTED"
        )
        assert restored.bars[0].data_quality.value == "HISTORICAL"
    assert (
        MarketDataProvider(tmp_path, source="auto")
        .history("AAA", START, END)
        .evidence[0]
        .provenance["cache"]
        == "MISS"
    )
    assert len(calls) == 5


def test_universe_dynamic_filtering_and_cache(tmp_path, monkeypatch):
    row = {
        "currency": "USD",
        "exchange": "NMS",
        "regularMarketTime": int(utc_now().timestamp()),
        "quoteType": "EQUITY",
    }
    rows = [
        {**row, "symbol": "AAA"},
        {**row, "symbol": "BBB", "currency": "GBP"},
        {**row, "symbol": "CCC", "quoteType": "ETF"},
        {**row, "symbol": "DDD", "regularMarketTime": 1},
        {**row, "symbol": "EEE"},
    ]
    calls = _fixture_stream(monkeypatch, {"finance": {"result": [{"quotes": rows}]}})
    provider = MarketDataProvider(tmp_path, source="yahoo")
    for _ in range(2):
        identities, description = provider.universe(5)
        assert [i.symbol for i in identities] == ["AAA", "EEE"] and "survivorship" in description
    assert len(calls) == 1 and provider.last_universe_evidence[0].provenance["cache"] == "HIT"


def test_openbb_wrong_profile_rejected(tmp_path, monkeypatch):
    provider = OpenBBDataProvider(tmp_path)
    now = utc_now()
    response = {"profile": [{"symbol": "BBB", "name": "Other", "exchange": "NYSE"}], "rows": []}
    monkeypatch.setattr(provider, "_request", lambda *a, **k: (response, now, now, Status.OK))
    batch = provider.history("AAA", START, END)
    assert batch.status == Status.INVALID_DATA and not batch.bars


def test_default_market_history_equity_pool_and_short_extended_cache(tmp_path, monkeypatch):
    row = {
        "ticker": "AAA",
        "last_timestamp": utc_now().isoformat(),
        "rows": 20,
        "status": "active",
        "dataset": "stocks/us",
    }
    meta, rows = _sample()
    calls = _fixture_stream(
        monkeypatch,
        {"results": [row, {**row, "ticker": "BBB", "status": "inactive"}]},
        meta,
        _ndjson(rows),
    )
    default = MarketDataProvider(tmp_path)
    symbols, description = default.universe(5)
    assert [item.symbol for item in symbols] == ["AAA"] and "US common-stock" in description
    extended = MarketDataProvider(tmp_path, source="market_history_extended")
    assert extended.universe(1)[0] == symbols
    assert extended.last_universe_evidence[0].provenance["cache"] == "HIT"
    assert default.history("AAA", START, END).status == Status.OK
    repeated = MarketDataProvider(tmp_path, source="market_history_extended").history(
        "AAA", START, END
    )
    assert repeated.evidence[0].provenance["cache"] == "HIT"
    assert len(calls) == 3 and all(url.startswith("https://getmarkethistory.com/") for url in calls)
    assert "start=" not in calls[-1]


def test_extended_preview_pacing_repeated_cache_and_retry_after(tmp_path, monkeypatch):
    class Clock:
        def __init__(self):
            self.now = 1_700_000_000.0
            self.sleeps = []

        def time(self):
            return self.now

        def monotonic(self):
            return self.now

        def sleep(self, seconds):
            self.sleeps.append(seconds)
            self.now += seconds

    clock = Clock()
    monkeypatch.setattr(market, "time", clock)
    monkeypatch.setattr(market, "_NEXT_PREVIEW", 0.0)
    meta, rows = _sample()
    calls = _fixture_stream(
        monkeypatch,
        meta,
        _ndjson(rows),
        meta,
        httpx.Response(429, headers={"Retry-After": "120"}),
        meta,
    )
    first = END - timedelta(days=750)
    provider = MarketDataProvider(tmp_path, source="market_history_extended")
    result = provider.history("AAA", first, END)
    assert result.status == Status.OK and "Dated preview" in result.evidence[0].diagnostics[1]
    assert calls[-1].endswith(f"?start={first}&end={END}")
    assert provider.history("AAA", first, END).evidence[0].provenance["cache"] == "HIT"
    assert clock.sleeps == [] and len(calls) == 2
    failed = provider.history("AAA", first + timedelta(days=1), END)
    assert failed.status == Status.RATE_LIMITED and clock.sleeps == [31.0]
    assert len(calls) == 4
    # The cooldown also applies in a new process using the same runtime.
    monkeypatch.setattr(market, "_NEXT_PREVIEW", 0.0)
    another = MarketDataProvider(tmp_path, source="market_history_extended")
    assert another.history("AAA", first + timedelta(days=2), END).status == Status.RATE_LIMITED
    assert len(calls) == 5 and calls[-1].endswith("stocks/us/AAA") and clock.sleeps == [31.0]


def test_sec_placeholder_and_invalid_headers_are_disabled(tmp_path, monkeypatch):
    for value in ("Name a@example.com", "Name\na@corp.test", "invalid"):
        monkeypatch.setenv("ALPHAMOSAIC_SEC_USER_AGENT", value)
        adapter = SecEdgarAdapter(tmp_path)
        assert adapter.health().status == Status.NOT_CONFIGURED
        with pytest.raises(RuntimeError, match="not configured"):
            adapter.fundamentals("AAA")


def test_sec_selects_newest_taxonomy_and_actual_average_equity(tmp_path, monkeypatch):
    adapter = SecEdgarAdapter(tmp_path)
    anchor = {
        "start": "2024-01-01",
        "end": "2024-12-31",
        "fp": "FY",
        "form": "10-K",
        "filed": "2025-02-12",
    }
    older = {
        "start": "2023-01-01",
        "end": "2023-12-31",
        "fp": "FY",
        "form": "10-K",
        "filed": "2024-02-12",
    }

    def concept(*items):
        return {"units": {"USD": list(items)}}

    facts = {
        "cik": 1,
        "facts": {
            "us-gaap": {
                "Revenues": concept({**older, "val": 120}),
                "RevenueFromContractWithCustomerExcludingAssessedTax": concept(
                    {**anchor, "val": 150}
                ),
                "NetIncomeLoss": concept({**anchor, "val": 10}),
                "StockholdersEquity": concept(
                    {**older, "start": None, "val": 40}, {**anchor, "start": None, "val": 60}
                ),
            }
        },
    }
    monkeypatch.setattr(
        adapter,
        "_get",
        lambda url: {"0": {"ticker": "AAA", "cik_str": 1}} if "company_tickers" in url else facts,
    )
    early = adapter.fundamentals("AAA", datetime(2025, 2, 13, 4, tzinfo=UTC))
    assert early and early.revenue == 120
    result = adapter.fundamentals("AAA", datetime(2025, 2, 13, 5, tzinfo=UTC))
    assert result and result.revenue == 150 and result.revenue_growth == 0.25
    assert (
        result.return_on_equity == 0.2 and result.field_evidence["return_on_equity"].unit == "ratio"
    )
    assert result.known_at == datetime(2025, 2, 13, 5, tzinfo=UTC)


@pytest.mark.live
@pytest.mark.skipif(
    os.environ.get("ALPHAMOSAIC_LIVE_MARKET") != "1", reason="explicit network opt-in required"
)
@pytest.mark.parametrize("source", ["yahoo", "market_history"])
def test_live_public_market(source, tmp_path: Path):
    provider = MarketDataProvider(tmp_path, source=source)
    end = completed_session(utc_now())
    for ticker in ("AAPL", "SPY", "QQQM"):
        result = provider.history(ticker, end - timedelta(days=190), end)
        assert result.status == Status.OK, result.evidence
        assert not validate_batch(
            result.identity,
            result.bars,
            utc_now(),
            purpose="PRICE_BENCHMARK" if ticker != "AAPL" else "STOCK_FACTORS",
        )
        repeated = provider.history(ticker, end - timedelta(days=190), end)
        assert repeated.bars == result.bars and repeated.evidence[0].provenance["cache"] == "HIT"
