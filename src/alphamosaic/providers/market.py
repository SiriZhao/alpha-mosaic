"""Daily market data router with per-source provenance and no synthetic backfill."""

import json
import math
import re
import sqlite3
import time
from contextlib import closing
from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from threading import Lock
from typing import Literal
from urllib.parse import urlsplit

import exchange_calendars as xcals
import httpx
from pydantic import BaseModel

from alphamosaic.core.contracts import (
    DataBatch,
    DataQuality,
    ProviderEvidence,
    ProviderHealth,
    SecurityIdentity,
    Status,
    utc_now,
)
from alphamosaic.core.progress import StudyProgress
from alphamosaic.data.validation import completed_session, validate_batch
from alphamosaic.providers.market_cache import MarketCache
from alphamosaic.providers.openbb import OpenBBDataProvider
from alphamosaic.providers.public_daily import (
    EXCHANGES,
    FIELDS,
    LICENSE,
    MARKET_HISTORY,
    MH_BASE,
    YAHOO,
    YAHOO_BASE,
    sample_series,
    sample_url,
    yahoo_series,
    yahoo_url,
)
from alphamosaic.providers.sec_edgar import SecEdgarAdapter

_SYMBOL = re.compile(r"[A-Z][A-Z0-9.-]{0,14}")
_PREVIEW_LOCK = Lock()
_PREVIEW_INTERVAL = 31.0
_NEXT_PREVIEW = 0.0
_UNIVERSE = {
    YAHOO: f"{YAHOO_BASE}/v1/finance/screener/predefined/saved?scrIds=most_actives&count=200",
    MARKET_HISTORY: f"{MH_BASE}/search?dataset=stocks/us&q=common%20stock&limit=100",
}
_SOURCES = {
    "auto": (YAHOO, MARKET_HISTORY),
    "yahoo": (YAHOO,),
    "market_history": (MARKET_HISTORY,),
    "market_history_extended": (MARKET_HISTORY,),
    "openbb": (),
}
_MALFORMED = (
    ValueError,
    TypeError,
    IndexError,
    KeyError,
    AttributeError,
    OverflowError,
    RecursionError,
)


class _Pool(BaseModel):
    identities: list[SecurityIdentity]
    evidence: ProviderEvidence
    description: str


class _Failure(Exception):
    def __init__(self, status: Status, reason: str):
        self.status = status
        super().__init__(reason)


def _retry_delay(value: str) -> float:
    if value.isdecimal() and len(value) < 10:
        return max(1, int(value))
    try:
        return max(1, (parsedate_to_datetime(value) - utc_now()).total_seconds())
    except (ValueError, TypeError, OverflowError):
        return 60


def _evidence(
    source: str,
    url: str,
    started: datetime,
    status: Status,
    diagnostics: list[str],
    *,
    symbol: str | None = None,
    count: int = 0,
    basis: Literal["UNKNOWN", "RAW", "NOT_APPLICABLE"] = "UNKNOWN",
    provenance: dict[str, str] | None = None,
) -> ProviderEvidence:
    now = utc_now()
    return ProviderEvidence(
        symbol=symbol,
        source=source,
        source_url=url,
        requested_at=started,
        completed_at=now,
        observed_at=now,
        known_at=now,
        as_of=now,
        currency="USD" if count else None,
        data_quality=DataQuality.HISTORICAL if count else DataQuality.MISSING,
        adjustment_policy=basis,
        provenance=provenance or {},
        license_scope=LICENSE[source],
        endpoint="history" if symbol else "universe",
        row_count=count,
        status=status,
        fields=(list(FIELDS) if symbol else ["symbol"]) if count else [],
        diagnostics=diagnostics,
    )


def _quality(batch: DataBatch, symbol: str, start: date, end: date) -> list[str]:
    identity = batch.identity
    if identity is None or identity.symbol != symbol:
        return ["IDENTITY_MISMATCH"]
    if not batch.bars:
        return ["EMPTY_HISTORY"]
    if batch.bars[0].session < start or batch.bars[-1].session > end:
        return ["OUT_OF_RANGE"]
    flags = validate_batch(
        identity,
        batch.bars,
        utc_now(),
        end_session=end,
        purpose="PRICE_BENCHMARK" if identity.security_type == "ETF" else "STOCK_FACTORS",
    )
    # The transport also serves short historical windows (e.g. forward observations).
    # Factor eligibility, including the 65-session rule, is checked by callers.
    return [item for item in flags if item != "INSUFFICIENT_HISTORY"]


def _mark(evidence: ProviderEvidence, cache: MarketCache) -> ProviderEvidence:
    return evidence.model_copy(
        update={
            "provenance": {**evidence.provenance, "cache": cache.state},
            "diagnostics": [*evidence.diagnostics, f"CACHE_{cache.state}"],
        }
    )


class MarketDataProvider:
    """One bounded request per source, plus one retry on transient server errors."""

    def __init__(
        self,
        runtime: Path,
        *,
        timeout: float = 8.0,
        cache_ttl: float = 900,
        source: str = "market_history",
        fundamentals: bool = False,
    ):
        if source not in _SOURCES:
            raise ValueError("expected one of " + ", ".join(_SOURCES))
        if (
            not math.isfinite(timeout)
            or timeout <= 0
            or not math.isfinite(cache_ttl)
            or cache_ttl < 0
        ):
            raise ValueError("positive timeout and nonnegative cache TTL required")
        self.source = source
        self.timeout = timeout
        self.cache = runtime.resolve() / "market-cache-v1"
        self.ttl = cache_ttl
        self.fundamentals = fundamentals
        self.sec = SecEdgarAdapter(runtime / "sec-cache", timeout=timeout, cache_ttl=cache_ttl)
        self.openbb = OpenBBDataProvider(runtime, timeout=timeout, fundamentals=fundamentals)
        self.last_universe_evidence: list[ProviderEvidence] = []
        self._last: ProviderEvidence | None = None
        self.progress: StudyProgress | None = None
        self._cooldown: dict[str, float] = {}
        self._lock = Lock()

    def health(self) -> ProviderHealth:
        if self.source == "openbb":
            return self.openbb.health()
        last = self._last
        valid = last is not None and last.status == Status.OK
        cached = bool(last and last.provenance.get("cache") == "HIT")
        return ProviderHealth(
            name="market-" + self.source,
            status=last.status if last else Status.PARTIAL,
            checked_at=utc_now(),
            capabilities=["US_UNIVERSE", "HISTORICAL_OHLCV", "ETF_BENCHMARK"],
            installed=True,
            configured=True,
            connected=valid and not cached,
            data_validated=valid,
            research_ready=False,
            last_test_at=last.completed_at if last else None,
            last_test_status=last.status if last else None,
            last_test={
                "symbol": last.symbol or "",
                "source": last.source,
                "cache": last.provenance.get("cache", ""),
                "status": last.status.value,
            }
            if last
            else {},
            diagnostics=[
                " -> ".join(_SOURCES[self.source]),
                "Historical, reconstructed, no provider redistribution grant",
                "Last price request only. Cache hits do not certify connectivity or signal quality.",
                *(
                    [
                        "Market History: raw daily bars, latest 100 sessions by default, nightly updates."
                    ]
                    if MARKET_HISTORY in _SOURCES[self.source]
                    else []
                ),
                *(
                    ["Dated requests above 190 days: up to two years, 31 seconds between requests."]
                    if self.source == "market_history_extended"
                    else []
                ),
                *(
                    ["Yahoo Finance requires appropriate rights. Chart adjustment is unverified."]
                    if YAHOO in _SOURCES[self.source]
                    else []
                ),
            ],
        )

    def _dated_preview(self, url: str) -> bytes:
        """Pace concurrent scans and successive CLI processes sharing the same home.

        Only the explicit two-year mode queues. The wait is separate from HTTP
        timeout. A longer Retry-After is persisted and returned, never slept out.
        """
        global _NEXT_PREVIEW
        if self.progress:
            while not _PREVIEW_LOCK.acquire(timeout=0.25):
                self.progress.check()
        else:
            _PREVIEW_LOCK.acquire()
        try:
            if self.progress:
                self.progress.check()
            try:
                self.cache.mkdir(parents=True, exist_ok=True)
                with closing(sqlite3.connect(self.cache / "preview.sqlite3", timeout=2)) as db:
                    db.execute(
                        "CREATE TABLE IF NOT EXISTS quota (id INTEGER PRIMARY KEY, next_at REAL)"
                    )
                    db.execute("BEGIN IMMEDIATE")
                    row = db.execute("SELECT next_at FROM quota WHERE id=1").fetchone()
                    now = time.monotonic()
                    wait = max(_NEXT_PREVIEW - now, row[0] - time.time() if row else 0)
                    if wait > _PREVIEW_INTERVAL + 1:
                        raise _Failure(
                            Status.RATE_LIMITED, f"Retry after {math.ceil(wait)} seconds"
                        )
                    if wait > 0:
                        if self.progress:
                            self.progress.pause(wait)
                        else:
                            time.sleep(wait)
                    if self.progress:
                        self.progress.check()
                    try:
                        return self._read(url, time.monotonic() + self.timeout, retry=False)
                    finally:
                        with self._lock:
                            until = self._cooldown.get(urlsplit(url).netloc, 0)
                        delay = max(_PREVIEW_INTERVAL, until - time.monotonic())
                        _NEXT_PREVIEW = time.monotonic() + delay
                        db.execute(
                            "INSERT OR REPLACE INTO quota VALUES (1, ?)", (time.time() + delay,)
                        )
                        db.commit()
            except (OSError, sqlite3.Error) as exc:
                raise _Failure(
                    Status.UNAVAILABLE, f"Preview quota store: {type(exc).__name__}"
                ) from exc
        finally:
            _PREVIEW_LOCK.release()

    def _read(self, url: str, deadline: float, *, retry: bool = True) -> bytes:
        host = urlsplit(url).netloc
        with self._lock:
            if self._cooldown.get(host, 0) > time.monotonic():
                raise _Failure(Status.RATE_LIMITED, "provider cooldown")
        for attempt in range(2):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise _Failure(Status.TIMEOUT, "source deadline")
            try:
                with httpx.stream(
                    "GET",
                    url,
                    timeout=remaining,
                    follow_redirects=False,
                    headers={"User-Agent": "AlphaMosaic (personal research)"},
                ) as response:
                    code = response.status_code
                    if code == 429 or (code >= 500 and "Retry-After" in response.headers):
                        delay = _retry_delay(response.headers.get("Retry-After", "60"))
                        with self._lock:
                            self._cooldown[host] = max(
                                self._cooldown.get(host, 0), time.monotonic() + delay
                            )
                        raise _Failure(
                            Status.RATE_LIMITED,
                            f"HTTP {code}, retry after {math.ceil(delay)} seconds",
                        )
                    if (
                        retry
                        and code in {502, 503, 504}
                        and attempt == 0
                        and "Retry-After" not in response.headers
                    ):
                        time.sleep(min(0.2, remaining / 4))
                        continue
                    if code != 200:
                        raise _Failure(
                            Status.EMPTY if code == 404 else Status.UNAVAILABLE, f"HTTP {code}"
                        )
                    content = bytearray()
                    for part in response.iter_bytes():
                        if time.monotonic() > deadline:
                            raise _Failure(Status.TIMEOUT, "source deadline")
                        content.extend(part)
                        if len(content) > 8_000_000:
                            raise _Failure(Status.INVALID_DATA, "response too large")
                    return bytes(content)
            except httpx.TimeoutException as exc:
                raise _Failure(Status.TIMEOUT, type(exc).__name__) from exc
            except (httpx.HTTPError, OSError) as exc:
                raise _Failure(Status.NETWORK_ERROR, type(exc).__name__) from exc
        raise _Failure(Status.UNAVAILABLE, "upstream unavailable")

    def _download(self, source: str, symbol: str, start: date, end: date) -> DataBatch:
        requested = utc_now()
        dated = self.source == "market_history_extended" and (end - start).days > 190
        url = (
            yahoo_url(symbol, start, end)
            if source == YAHOO
            else (sample_url(symbol, start, end) if dated else sample_url(symbol))
        )
        deadline = time.monotonic() + self.timeout
        try:

            def request(target: str) -> bytes:
                if dated and target == url:
                    return self._dated_preview(target)
                return self._read(target, deadline)

            series = (
                yahoo_series(request, symbol, start, end)
                if source == YAHOO
                else sample_series(request, symbol, start, end, dated=dated)
            )
            batch = DataBatch(
                identity=series.identity, bars=series.bars, evidence=[], status=Status.OK
            )
            flags = _quality(batch, symbol, start, end)
            if flags:
                status = (
                    Status.EMPTY
                    if not series.bars
                    else Status.STALE
                    if flags == ["STALE_HISTORY"]
                    else Status.INVALID_DATA
                )
                raise _Failure(status, ", ".join(flags))
            calendar = xcals.get_calendar("XNYS")
            missing = len(calendar.sessions_in_range(start, series.bars[0].session)) - 1
            notes = ["RECONSTRUCTED at retrieval; not certified point-in-time"]
            if source == MARKET_HISTORY:
                notes.append(
                    (
                        "Dated preview limited to two years"
                        if dated
                        else "Latest 100-session preview only"
                    )
                    + "; raw prices may include corporate actions"
                )
            if missing:
                notes.append(f"TRUNCATED_HISTORY: {missing} leading sessions unavailable")
            evidence = _evidence(
                source,
                url,
                requested,
                Status.OK,
                notes,
                symbol=symbol,
                count=len(series.bars),
                basis=series.basis,
                provenance={
                    "requested_start": str(start),
                    "requested_end": str(end),
                    "first_session": str(series.bars[0].session),
                    "last_session": str(series.bars[-1].session),
                    "missing_leading_sessions": str(missing),
                    "identity_url": url if source == YAHOO else f"{MH_BASE}/stocks/us/{symbol}",
                },
            )
            return batch.model_copy(update={"evidence": [evidence]})
        except _Failure as exc:
            status, diagnostics = exc.status, [str(exc)]
        except _MALFORMED as exc:
            status, diagnostics = (
                Status.INVALID_DATA,
                [f"Normalization rejected: {type(exc).__name__}"],
            )
        evidence = _evidence(source, url, requested, status, diagnostics, symbol=symbol)
        return DataBatch(status=status, evidence=[evidence])

    def _prices(self, symbol: str, start: date, end: date) -> DataBatch:
        if self.source == "openbb":
            return self.openbb.history(symbol, start, end)
        # Keep the scan and replay horizons warm independently. The full dates
        # remain in the key, so different windows can never alias.
        span = (end - start).days
        horizon = "short" if span < 100 else "scan" if span < 365 else "replay"
        routing = (
            "market_history"
            if self.source == "market_history_extended" and span <= 190
            else self.source
        )
        slot = f"{routing}-{symbol}-{horizon}"
        cache = MarketCache(self.cache, self.ttl, slot, f"{slot}-{start}-{end}")
        with cache.lock:
            cached = cache.read(DataBatch)
            if cached:
                if self._reusable(cached, symbol, start, end):
                    return cached.model_copy(
                        update={
                            "evidence": [_mark(cached.evidence[0], cache), *cached.evidence[1:]],
                        }
                    )
                cache.state = "REJECTED"
            failures: list[ProviderEvidence] = []
            for source in _SOURCES[self.source]:
                batch = self._download(source, symbol, start, end)
                if batch.status == Status.OK:
                    evidence = batch.evidence[0]
                    if failures:
                        evidence = evidence.model_copy(
                            update={
                                "diagnostics": [
                                    *evidence.diagnostics,
                                    "FALLBACK: "
                                    + ", ".join(
                                        f"{item.source} {item.status.value}" for item in failures
                                    ),
                                ],
                            }
                        )
                    cached = batch.model_copy(update={"evidence": [evidence, *failures]})
                    cache.write(cached)
                    return batch.model_copy(
                        update={"evidence": [_mark(evidence, cache), *failures]}
                    )
                failures.extend(batch.evidence)
            return DataBatch(status=failures[0].status, evidence=failures)

    def _reusable(self, batch: DataBatch, symbol: str, start: date, end: date) -> bool:
        if not batch.evidence or batch.status != Status.OK or batch.fundamentals is not None:
            return False
        e = batch.evidence[0]
        dated = self.source == "market_history_extended" and (end - start).days > 190
        expected_url = (
            yahoo_url(symbol, start, end)
            if e.source == YAHOO
            else (sample_url(symbol, start, end) if dated else sample_url(symbol))
        )
        return (
            e.source in _SOURCES[self.source]
            and e.source_url == expected_url
            and e.symbol == symbol
            and e.status == Status.OK
            and e.row_count == len(batch.bars)
            and e.adjustment_policy == ("RAW" if e.source == MARKET_HISTORY else "UNKNOWN")
            and e.known_at == e.completed_at == e.as_of
            and batch.identity is not None
            and batch.identity.as_of <= e.known_at
            and (symbol not in {"SPY", "QQQM"} or batch.identity.security_type == "ETF")
            and e.provenance.get("requested_start") == str(start)
            and e.provenance.get("requested_end") == str(end)
            and e.data_quality == DataQuality.HISTORICAL
            and e.pit_status == "RECONSTRUCTED"
            and 0 <= (utc_now() - e.completed_at).total_seconds() < self.ttl
            and all(
                b.source == e.source
                and b.source_url == e.source_url
                and b.data_quality == e.data_quality
                and b.pit_status == e.pit_status
                and b.observed_at <= b.known_at <= e.known_at
                and b.adjustment_policy == e.adjustment_policy
                for b in batch.bars
            )
            and not _quality(batch, symbol, start, end)
        )

    def history(self, symbol: str, start: date, end: date) -> DataBatch:
        symbol = symbol.strip().upper()
        if not _SYMBOL.fullmatch(symbol) or start > end:
            raise ValueError("invalid US ticker or date range")
        calendar = xcals.get_calendar("XNYS")
        last = min(end, completed_session(utc_now()))
        last = calendar.date_to_session(last, direction="previous").date()
        if start > last:
            if self.source == "openbb":
                return self.openbb.history(symbol, start, end)
            source = _SOURCES[self.source][0]
            self._last = _evidence(
                source,
                YAHOO_BASE if source == YAHOO else MH_BASE,
                utc_now(),
                Status.EMPTY,
                ["Range contains no completed sessions"],
                symbol=symbol,
            )
            return DataBatch(status=Status.EMPTY, evidence=[self._last])
        batch = self._prices(symbol, start, last)
        self._last = batch.evidence[0]
        if (
            not self.fundamentals
            or batch.status != Status.OK
            or batch.fundamentals
            or not batch.identity
            or batch.identity.security_type == "ETF"
        ):
            return batch
        note = "MISSING_FUNDAMENTALS: SEC contact not configured"
        if self.sec.health().status == Status.OK:
            try:
                facts = self.sec.fundamentals(symbol, utc_now())
                if facts is not None:
                    return batch.model_copy(update={"fundamentals": facts})
                note = "MISSING_FUNDAMENTALS: SEC annual facts unavailable"
            except (httpx.HTTPError, OSError, RuntimeError, *_MALFORMED) as exc:
                note = f"MISSING_FUNDAMENTALS: SEC {type(exc).__name__}"
        evidence = batch.evidence[0].model_copy(
            update={
                "diagnostics": [*batch.evidence[0].diagnostics, note],
            }
        )
        return batch.model_copy(update={"evidence": [evidence, *batch.evidence[1:]]})

    def _pool(self, source: str, limit: int, session: date) -> _Pool:
        url = _UNIVERSE[source]
        started = utc_now()
        payload = json.loads(self._read(url, time.monotonic() + self.timeout))
        now = utc_now()
        if source == YAHOO:
            rows = payload["finance"]["result"][0]["quotes"]
            description = "Yahoo Finance most-active US equities; current constituents only"
        else:
            rows = sorted(payload["results"], key=lambda row: row["rows"], reverse=True)
            description = (
                "Market History US common-stock name search, ranked by historical minute-bar count "
                "(not dollar volume); limited catalog; listing and currency checked on history fetch"
            )
        selected: dict[str, SecurityIdentity] = {}
        for row in rows:
            ticker = row.get("symbol" if source == YAHOO else "ticker", "")
            if not _SYMBOL.fullmatch(ticker) or ticker in selected:
                continue
            exchange = "UNKNOWN"
            if source == YAHOO:
                exchange = EXCHANGES.get(row.get("exchange"), "")
                if (
                    row.get("quoteType") != "EQUITY"
                    or row.get("currency") != "USD"
                    or not exchange
                    or not row.get("regularMarketTime")
                    or not session
                    <= datetime.fromtimestamp(row["regularMarketTime"], UTC).date()
                    <= now.date()
                ):
                    continue
            elif (
                row.get("dataset") != "stocks/us"
                or row.get("status") != "active"
                or (row.get("last_timestamp") or "")[:10] < str(session)
            ):
                continue
            selected[ticker] = SecurityIdentity(
                symbol=ticker,
                exchange=exchange,
                currency="USD",
                as_of=now,
                active=True,
                identity_verified=source == YAHOO,
                identity_source=description,
            )
            if len(selected) == limit:
                break
        if not selected:
            raise _Failure(Status.EMPTY, "No current listed symbols")
        evidence = _evidence(
            source,
            url,
            started,
            Status.OK,
            [description],
            count=len(selected),
            basis="NOT_APPLICABLE",
            provenance={"session": str(session)},
        )
        return _Pool(identities=list(selected.values()), evidence=evidence, description=description)

    def universe(self, limit: int) -> tuple[list[SecurityIdentity], str]:
        if not 1 <= limit <= 100:
            raise ValueError("universe limit must be 1..100")
        if self.source == "openbb":
            result = self.openbb.universe(limit)
            self.last_universe_evidence = self.openbb.last_universe_evidence
            return result
        session = completed_session(utc_now())
        # Both Market History modes use the same public catalog query. Preserve
        # its complete result when the caller changes the local scan budget.
        route = "market_history" if self.source == "market_history_extended" else self.source
        slot = f"universe-{route}"
        cache = MarketCache(self.cache, self.ttl, slot, f"{slot}-{session}")
        failures: list[ProviderEvidence] = []
        with cache.lock:
            pool = cache.read(_Pool)
            if pool and (
                pool.evidence.source not in _SOURCES[self.source]
                or pool.evidence.status != Status.OK
                or pool.evidence.source_url != _UNIVERSE[pool.evidence.source]
                or pool.evidence.data_quality != DataQuality.HISTORICAL
                or pool.evidence.row_count != len(pool.identities)
                or any(item.as_of > pool.evidence.completed_at for item in pool.identities)
                or not 0 <= (utc_now() - pool.evidence.completed_at).total_seconds() < self.ttl
                or pool.evidence.provenance.get("session") != str(session)
                or not 0 < len(pool.identities) <= 100
            ):
                pool = None
                cache.state = "REJECTED"
            if pool is None:
                for source in _SOURCES[self.source]:
                    requested = utc_now()
                    try:
                        pool = self._pool(source, 100, session)
                        if not failures:
                            cache.write(pool)
                        break
                    except _Failure as exc:
                        status, reason = exc.status, str(exc)
                    except _MALFORMED as exc:
                        status, reason = (
                            Status.INVALID_DATA,
                            f"Normalization rejected: {type(exc).__name__}",
                        )
                    failures.append(
                        _evidence(source, _UNIVERSE[source], requested, status, [reason])
                    )
            if pool is None:
                self.last_universe_evidence = failures
                return [], "Market discovery unavailable; see provider evidence"
            self.last_universe_evidence = [_mark(pool.evidence, cache), *failures]
            return pool.identities[:limit], pool.description + "; survivorship-biased"
