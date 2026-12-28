"""OpenBB V5 Nasdaq adapter; no synthetic fallback and no real-time claim."""

import json
import re
import subprocess
import sys
from datetime import date, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

import exchange_calendars as xcals

from alphamosaic.core.contracts import (
    CompanyFundamentals,
    DataBatch,
    DataQuality,
    HistoricalBar,
    ProviderEvidence,
    ProviderHealth,
    SecurityIdentity,
    Status,
    utc_now,
)
from alphamosaic.data.validation import completed_session, validate_batch

SOURCE = "OpenBB V5 / Nasdaq public website"
LICENSE_SCOPE = (
    "Nasdaq website terms; personal noncommercial research; no data redistribution grant"
)


def classify_error(text: str) -> Status:
    lowered = text.lower()
    if "429" in lowered or "quota" in lowered or "rate limit" in lowered:
        return Status.QUOTA
    if "timeout" in lowered or "timed out" in lowered:
        return Status.TIMEOUT
    if "validation" in lowered or "jsondecode" in lowered:
        return Status.INVALID_DATA
    if any(part in lowered for part in ("dns", "connect", "ssl", "getaddrinfo", "unreachable")):
        return Status.NETWORK_ERROR
    if "empty" in lowered or "no historical" in lowered or "no results" in lowered:
        return Status.EMPTY
    return Status.NETWORK_ERROR


def _worker_error(response: dict[str, Any]) -> tuple[dict[str, Any], Status]:
    """A worker exception can contain a private URL, response body or header."""
    category = response.get("error_type")
    allowed = {
        Status.QUOTA,
        Status.TIMEOUT,
        Status.NETWORK_ERROR,
        Status.INVALID_DATA,
        Status.EMPTY,
        Status.UNAVAILABLE,
    }
    if isinstance(category, str) and category in allowed:
        status = Status(category)
    else:
        status = classify_error(str(response))
    known = {
        "RATE_LIMIT",
        "TIMEOUT",
        "DNS",
        "TLS",
        "CONNECTION",
        "VALIDATION",
        "NO_HISTORY",
        "NO_RESULTS",
        "UPSTREAM_FAILURE",
        "HTTP_401",
        "HTTP_403",
        "HTTP_404",
        "HTTP_408",
        "HTTP_500",
        "HTTP_502",
        "HTTP_503",
        "HTTP_504",
    }
    reason = response.get("error")
    label = reason if isinstance(reason, str) and reason in known else "UPSTREAM_FAILURE"
    return {"diagnostics": [f"{status.value} {label}"]}, status


class OpenBBDataProvider:
    def __init__(self, runtime: Path, timeout: float = 40, fundamentals: bool = False):
        self.runtime = runtime.resolve()
        self.timeout = timeout
        self.fundamentals = fundamentals
        self.last_universe_evidence: list[ProviderEvidence] = []
        self.last_history_test: dict[str, str] = {}

    def health(self) -> ProviderHealth:
        try:
            installed = version("openbb-core")
            nasdaq = version("openbb-nasdaq")
            status = Status.OK if installed == "2.0.1" and nasdaq == "2.0.0" else Status.UNSUPPORTED
        except PackageNotFoundError:
            installed, status = None, Status.NOT_INSTALLED
        return ProviderHealth(
            name="openbb-nasdaq",
            status=Status.PARTIAL
            if status == Status.OK and self.last_history_test.get("data_validated") != "true"
            else status,
            checked_at=utc_now(),
            version=installed,
            installed=installed is not None,
            configured=installed is not None,
            connected=self.last_history_test.get("connected") == "true",
            data_validated=self.last_history_test.get("data_validated") == "true",
            research_ready=False,
            last_test=self.last_history_test,
            capabilities=[
                "US_UNIVERSE",
                "HISTORICAL_OHLCV",
                "PROFILE",
                "INCOME_STATEMENT",
                "RATIOS",
                "ETF_BENCHMARK",
                "INDEX_HISTORY",
            ],
            diagnostics=[
                "Installation health only; live access tested separately",
                "No API key required for selected website endpoints",
                "Macro providers need separate adapters; not connected",
            ],
        )

    def _request(
        self, operation: str, **params: Any
    ) -> tuple[dict[str, Any], datetime, datetime, Status]:
        requested = utc_now()
        if self.health().status not in {Status.OK, Status.PARTIAL}:
            return (
                {"diagnostics": ["OpenBB extra missing or unsupported version"]},
                requested,
                utc_now(),
                self.health().status,
            )
        request = {
            "operation": operation,
            "runtime": str(self.runtime),
            "timeout": self.timeout,
            **params,
        }
        try:
            result = subprocess.run(
                [sys.executable, "-m", "alphamosaic.integrations.openbb_worker"],
                input=json.dumps(request),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout + 8,
                check=False,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            )
            if result.returncode:
                response = {"diagnostics": [f"worker exited {result.returncode}"]}
                status = Status.UNAVAILABLE
            else:
                response = json.loads(result.stdout)
                if not isinstance(response, dict):
                    raise ValueError("invalid worker response")
                if response.get("status") != "OK":
                    response, status = _worker_error(response)
                else:
                    rows = response.get("rows")
                    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
                        raise ValueError("invalid worker rows")
                    status = Status.OK
        except subprocess.TimeoutExpired:
            response, status = (
                {"diagnostics": ["Isolated worker deadline exceeded"]},
                Status.TIMEOUT,
            )
        except (OSError, ValueError):
            response, status = (
                {"diagnostics": ["Worker transport/JSON failure"]},
                Status.INVALID_DATA,
            )
        return response, requested, utc_now(), status

    @staticmethod
    def _evidence(
        operation: str,
        symbol: str | None,
        requested: datetime,
        completed: datetime,
        status: Status,
        rows: list[dict[str, Any]],
        diagnostics: list[str],
    ) -> ProviderEvidence:
        url = (
            "https://api.nasdaq.com/api/screener/stocks?download=true"
            if symbol is None
            else f"https://www.nasdaq.com/market-activity/{'etf' if symbol in {'SPY', 'QQQM'} else 'stocks'}/{symbol.lower()}/historical"
        )
        return ProviderEvidence(
            symbol=symbol,
            source=SOURCE,
            source_url=url,
            observed_at=completed,
            known_at=completed,
            as_of=completed,
            currency="USD",
            data_quality=DataQuality.HISTORICAL if rows else DataQuality.MISSING,
            adjustment_policy="UNKNOWN",
            provenance={
                "adapter": "OpenBB Fetcher SDK",
                "openbb-core": "2.0.1",
                "openbb-nasdaq": "2.0.0",
            },
            license_scope=LICENSE_SCOPE,
            endpoint=operation,
            requested_at=requested,
            completed_at=completed,
            status=status,
            row_count=len(rows),
            fields=sorted({key for row in rows for key in row}),
            diagnostics=diagnostics,
        )

    def universe(self, limit: int) -> tuple[list[SecurityIdentity], str]:
        response, requested, completed, status = self._request("universe")
        rows = response.get("rows", [])
        self.last_universe_evidence = [
            self._evidence(
                "universe",
                None,
                requested,
                completed,
                status,
                rows,
                response.get("diagnostics", []),
            )
        ]
        if status != Status.OK:
            return [], "OpenBB Nasdaq current screener unavailable"
        # Bound the price-fetch budget AFTER discovery from the broad accessible pool.
        # Current large-cap sample is a research universe, not historical index membership.
        rows.sort(key=lambda row: float(row.get("market_cap") or 0), reverse=True)
        identities: list[SecurityIdentity] = []
        seen: set[str] = set()
        for row in rows:
            symbol = str(row.get("symbol", "")).upper()
            name = str(row.get("name", "")).lower()
            if not re.fullmatch(r"[A-Z][A-Z0-9.-]{0,14}", symbol) or symbol in seen:
                continue
            if any(word in name for word in ("preferred", "warrant", "depositary shares", "units")):
                continue
            seen.add(symbol)
            identities.append(
                SecurityIdentity(
                    symbol=symbol,
                    exchange=row["exchange"],
                    currency="USD",
                    active=True,
                    identity_source=SOURCE + " exchange-filtered screener",
                    identity_verified=True,
                    as_of=completed,
                )
            )
            if len(identities) == limit:
                break
        return (
            identities,
            "Nasdaq current Nasdaq/NYSE/AMEX screener; market-cap budget sample; survivorship-biased",
        )

    def history(self, symbol: str, start: date, end: date) -> DataBatch:
        if not re.fullmatch(r"[A-Z][A-Z0-9.-]{0,14}", symbol) or start > end:
            raise ValueError("valid symbol and ordered history dates required")
        response, requested, completed, status = self._request(
            "history", symbol=symbol, start=str(start), end=str(end), fundamentals=self.fundamentals
        )
        rows = response.get("rows", [])
        diagnostics = response.get("diagnostics", [])
        evidence = self._evidence(
            "history+profile"
            + ("+fundamentals" if self.fundamentals and symbol not in {"SPY", "QQQM"} else ""),
            symbol,
            requested,
            completed,
            status,
            rows,
            diagnostics,
        )
        if status != Status.OK:
            self.last_history_test = {
                "symbol": symbol,
                "tested_at": completed.isoformat(),
                "status": status.value,
                "connected": "false",
                "data_validated": "false",
            }
            return DataBatch(evidence=[evidence], status=status)
        try:
            profiles = response.get("profile")
            if not isinstance(profiles, list) or not profiles or not isinstance(profiles[0], dict):
                raise ValueError("missing security profile")
            profile = profiles[0]
            if str(profile.get("symbol") or "").upper() != symbol:
                raise ValueError("profile symbol mismatch")
            if profile.get("currency") not in {None, "USD"}:
                raise ValueError("unsupported profile currency")
            exchange = str(profile.get("exchange") or "").upper()
            etf = symbol in {"SPY", "QQQM"}
            identity = SecurityIdentity(
                symbol=symbol,
                exchange=exchange or "UNKNOWN",
                currency="USD",
                active=bool(profile.get("name")) or etf,
                identity_source=SOURCE + " current profile",
                identity_verified=bool(
                    profile.get("name")
                    and ((etf and profile.get("symbol") == symbol) or (not etf and exchange))
                ),
                security_type="ETF" if etf else "STOCK",
                as_of=completed,
            )
            calendar = xcals.get_calendar("XNYS")
            bars = []
            for row in rows:
                if row.get("symbol") is not None and str(row["symbol"]).upper() != symbol:
                    raise ValueError("history symbol mismatch")
                if row.get("currency") not in {None, "USD"}:
                    raise ValueError("history currency mismatch")
                session = date.fromisoformat(str(row["date"])[:10])
                if not start <= session <= end:
                    raise ValueError("bar outside requested date range")
                close_time = calendar.session_close(session).to_pydatetime()
                bars.append(
                    HistoricalBar(
                        symbol=symbol,
                        source=SOURCE,
                        source_url=evidence.source_url,
                        session=session,
                        observed_at=close_time,
                        known_at=completed,
                        as_of=completed,
                        currency="USD",
                        data_quality=DataQuality.HISTORICAL,
                        adjustment_policy="UNKNOWN",
                        provenance={
                            "retrieved_at": completed.isoformat(),
                            "pit": "reconstructed; revisions not certified",
                        },
                        license_scope=LICENSE_SCOPE,
                        open=row["open"],
                        high=row["high"],
                        low=row["low"],
                        close=row["close"],
                        volume=row.get("volume"),
                    )
                )
            missing_volume = sum(bar.volume is None for bar in bars)
            if missing_volume:
                evidence = evidence.model_copy(
                    update={
                        "diagnostics": [
                            *diagnostics,
                            f"MISSING_VOLUME: {missing_volume} bars; price use only",
                        ]
                    }
                )
            fundamental = None
            raw = response.get("fundamentals") or {}
            if raw:
                if not isinstance(raw, dict):
                    raise ValueError("invalid financial statement")
                period = date.fromisoformat(str(raw["date"])[:10]) if raw.get("date") else None
                # Nasdaq supplies the latest statement without a publication timestamp.
                # A query for old bars cannot backdate a current statement.
                blocked = None
                if period is None:
                    blocked = "MISSING_FISCAL_PERIOD"
                elif period > min(end, completed.date()):
                    blocked = "POST_HISTORY_PERIOD"
                elif end < completed_session(completed):
                    blocked = "PUBLICATION_TIME_UNVERIFIED"
                if blocked:
                    diagnostics = [*diagnostics, blocked]
                    provenance = dict(evidence.provenance)
                    if period:
                        provenance["withheld_fiscal_period"] = str(period)
                    evidence = evidence.model_copy(
                        update={
                            "diagnostics": [*evidence.diagnostics, blocked],
                            "provenance": provenance,
                        }
                    )
                    raw = {}
            if raw:
                fields = {
                    key: raw.get(key) for key in ("revenue", "net_income", "return_on_equity")
                }
                fundamental = CompanyFundamentals(
                    symbol=symbol,
                    source=SOURCE,
                    source_url=f"https://www.nasdaq.com/market-activity/stocks/{symbol.lower()}/financials",
                    observed_at=completed,
                    known_at=completed,
                    as_of=completed,
                    currency="USD",
                    data_quality=DataQuality.HISTORICAL,
                    adjustment_policy="NOT_APPLICABLE",
                    provenance={
                        "publication_time": "not supplied; conservatively known at retrieval"
                    },
                    license_scope=LICENSE_SCOPE,
                    fiscal_period=date.fromisoformat(str(raw["date"])[:10])
                    if raw.get("date")
                    else None,
                    revenue=fields["revenue"],
                    net_income=fields["net_income"],
                    return_on_equity=fields["return_on_equity"],
                    missing_fields=[key for key, value in fields.items() if value is None]
                    + ["pe_ratio", "equity", "debt", "market_cap", "published_at"],
                )

            calendar_end = calendar.date_to_session(end, direction="previous").date()
            flags = validate_batch(
                identity,
                bars,
                completed,
                purpose="PRICE_BENCHMARK" if etf else "STOCK_FACTORS",
                end_session=calendar_end,
            )
            failures = [flag for flag in flags if flag != "INSUFFICIENT_HISTORY"]
            if failures:
                invalid_status = (
                    Status.EMPTY
                    if not bars
                    else Status.STALE
                    if failures == ["STALE_HISTORY"]
                    else Status.INVALID_DATA
                )
                self.last_history_test = {
                    "symbol": symbol,
                    "tested_at": completed.isoformat(),
                    "status": invalid_status.value,
                    "connected": "true",
                    "data_validated": "false",
                }
                invalid = evidence.model_copy(
                    update={
                        "status": invalid_status,
                        "diagnostics": [*evidence.diagnostics, *failures],
                    }
                )
                return DataBatch(status=invalid_status, evidence=[invalid])
            if bars and bars[0].session > calendar.date_to_session(start, direction="next").date():
                flags.append("TRUNCATED_HISTORY")
            if diagnostics and self.fundamentals and not etf:
                flags.append("INCOMPLETE_FUNDAMENTALS")
            result_status = Status.PARTIAL if flags else Status.OK
            self.last_history_test = {
                "symbol": symbol,
                "tested_at": completed.isoformat(),
                "status": result_status.value,
                "connected": "true",
                "data_validated": "false" if flags else "true",
            }
            if flags:
                evidence = evidence.model_copy(
                    update={"status": result_status, "diagnostics": [*evidence.diagnostics, *flags]}
                )
            return DataBatch(
                identity=identity,
                bars=bars,
                fundamentals=fundamental,
                evidence=[evidence],
                status=result_status,
            )
        except (ValueError, KeyError, TypeError) as exc:
            self.last_history_test = {
                "symbol": symbol,
                "tested_at": completed.isoformat(),
                "status": "INVALID_DATA",
                "connected": "true",
                "data_validated": "false",
            }
            invalid = evidence.model_copy(
                update={
                    "status": Status.INVALID_DATA,
                    "diagnostics": diagnostics + [f"Normalization rejected: {type(exc).__name__}"],
                }
            )
            return DataBatch(evidence=[invalid], status=Status.INVALID_DATA)
