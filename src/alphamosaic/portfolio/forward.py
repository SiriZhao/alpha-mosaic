"""Immutable forward-paper signal evidence and horizon evaluation.

This store records research observations only. It never submits orders and never
converts an observation into a real-account return.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import exchange_calendars as xcals

from alphamosaic.core.contracts import DataQuality, HistoricalBar, utc_now

_HORIZONS = (5, 20, 60)


def _iso(value: datetime | date | str) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, date) and not isinstance(value, datetime):
        return value.isoformat()
    if value.tzinfo is None:
        raise ValueError("aware timestamp required")
    return value.astimezone(UTC).isoformat()


def _payload_hash(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class ForwardPaperStore:
    def __init__(self, root: Path):
        self.path = root.resolve() / "forward-paper.sqlite"

    @contextmanager
    def _connect(self, *, read_only: bool = False) -> Iterator[sqlite3.Connection]:
        if not read_only:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        database = f"{self.path.as_uri()}?mode=ro" if read_only else self.path
        # A sqlite connection context commits/rolls back, but does not close the handle.
        with closing(sqlite3.connect(database, uri=read_only)) as connection, connection:
            connection.execute("PRAGMA foreign_keys=ON")
            yield connection

    def initialize(self, initial_cash: float = 100_000) -> dict[str, Any]:
        if not 0 < initial_cash <= 1_000_000_000:
            raise ValueError("finite positive paper cash required")
        with self._connect() as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS account (id INTEGER PRIMARY KEY CHECK(id=1), created_at TEXT NOT NULL, cash REAL NOT NULL)"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS signals (id TEXT PRIMARY KEY, symbol TEXT NOT NULL, known_at TEXT NOT NULL, payload TEXT NOT NULL)"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS outcomes (id TEXT PRIMARY KEY, signal_id TEXT NOT NULL, qualified INTEGER NOT NULL, payload TEXT NOT NULL)"
            )
            # Pending evaluations are observations, not final outcomes. This
            # table is append-only so a late bar can advance a signal without
            # rewriting an earlier NOT_TRIGGERED/HOLDING record.
            connection.execute(
                "CREATE TABLE IF NOT EXISTS observations (id TEXT PRIMARY KEY, signal_id TEXT NOT NULL, horizon TEXT NOT NULL, observed_at TEXT NOT NULL, payload TEXT NOT NULL)"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS mature_outcomes (id TEXT PRIMARY KEY, signal_id TEXT NOT NULL, qualified INTEGER NOT NULL, payload TEXT NOT NULL)"
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS observed_bars (signal_id TEXT NOT NULL, symbol TEXT NOT NULL, session TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(signal_id, symbol, session))"
            )
            # Non-destructive v1 migration: preserve every legacy row verbatim,
            # and separate final results from provisional observations in v2.
            for legacy_id, legacy_signal, qualified, raw in connection.execute(
                "SELECT id, signal_id, qualified, payload FROM outcomes"
            ).fetchall():
                legacy = json.loads(raw)
                if legacy.get("status") == "AT_HORIZON":
                    connection.execute(
                        "INSERT OR IGNORE INTO mature_outcomes VALUES (?, ?, ?, ?)",
                        (legacy_id, legacy_signal, qualified, raw),
                    )
                else:
                    connection.execute(
                        "INSERT OR IGNORE INTO observations VALUES (?, ?, ?, ?, ?)",
                        ("legacy:" + legacy_id, legacy_signal, legacy.get("horizon", "UNKNOWN"), "LEGACY_UNRECORDED", raw),
                    )
            connection.execute(
                "INSERT OR IGNORE INTO account VALUES (1, ?, ?)",
                (utc_now().isoformat(), initial_cash),
            )
        return self.status()

    def status(self) -> dict[str, Any]:
        if not self.path.exists():
            return {
                "status": "NOT_CONFIGURED",
                "broker_enabled": False,
                "observations": [],
                "diagnostics": ["paper account not initialized"],
            }
        with self._connect(read_only=True) as connection:
            account = connection.execute(
                "SELECT created_at, cash FROM account WHERE id=1"
            ).fetchone()
            signals = connection.execute("SELECT COUNT(*) FROM signals").fetchone()[0]
            tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            outcome_table = "mature_outcomes" if "mature_outcomes" in tables else "outcomes"
            outcomes = connection.execute(
                f"SELECT COUNT(*) FROM {outcome_table} WHERE qualified=1"
            ).fetchone()[0]
        if account is None:
            return {
                "status": "BLOCKED",
                "broker_enabled": False,
                "diagnostics": ["account row missing"],
            }
        return {
            "status": "READY",
            "account_state": "INITIALIZED_EMPTY" if not signals else "FORWARD_TESTING",
            "kind": "FORWARD_PAPER",
            "created_at": account[0],
            "initial_cash_usd": account[1],
            "signal_count": signals,
            "qualified_observations": outcomes,
            "return": None,
            "observations": [],
            "broker_enabled": False,
            "diagnostics": [
                "Research signal tracking only; no trades, fills or real-account returns"
            ],
        }

    def freeze_signal(
        self,
        *,
        symbol: str,
        price_reference: float,
        research_horizon: str = "T+5/T+20/T+60",
        signal_id: str | None = None,
        issued_at: datetime | None = None,
        as_of: datetime | None = None,
        source_hash: str | None = None,
        model_version: str = "alphamosaic-unknown",
        signal_direction: str = "NEUTRAL",
        entry_conditions: dict[str, Any] | None = None,
        invalidation_conditions: dict[str, Any] | None = None,
        benchmark: str = "SPY",
        fees_assumption: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Insert an immutable signal; reusing an id requires byte-identical payload."""
        if not re.fullmatch(r"[A-Z][A-Z0-9.-]{0,14}", symbol.upper()) or not math.isfinite(price_reference) or price_reference <= 0:
            raise ValueError("symbol and positive price_reference required")
        issued_at = issued_at or utc_now()
        as_of = as_of or issued_at
        if issued_at.tzinfo is None or as_of.tzinfo is None or as_of > issued_at:
            raise ValueError("aware as_of must not be after issued_at")
        benchmark = benchmark.upper()
        if not re.fullmatch(r"[A-Z][A-Z0-9.-]{0,14}", benchmark):
            raise ValueError("valid benchmark symbol required")
        if signal_direction not in {"BULLISH", "BEARISH", "NEUTRAL"}:
            raise ValueError("unsupported signal direction")
        trigger = (entry_conditions or {}).get("trigger_price")
        if trigger is not None and (
            signal_direction == "NEUTRAL" or not isinstance(trigger, (int, float))
            or isinstance(trigger, bool) or not math.isfinite(trigger) or trigger <= 0
        ):
            raise ValueError("positive trigger_price and directional signal required")
        for key in ("fee_bps", "slippage_bps"):
            value = (fees_assumption or {}).get(key, 0)
            if not isinstance(value, (int, float)) or isinstance(value, bool) or not 0 <= value <= 1000:
                raise ValueError("fees_assumption bps must be in 0..1000")
        signal_id = signal_id or uuid4().hex
        payload: dict[str, Any] = {
            "signal_id": signal_id,
            "symbol": symbol.upper(),
            "issued_at": _iso(issued_at),
            "as_of": _iso(as_of),
            "price_reference": float(price_reference),
            "research_horizon": research_horizon,
            "model_version": model_version,
            "signal_direction": signal_direction,
            "entry_conditions": entry_conditions or {},
            "invalidation_conditions": invalidation_conditions or {},
            "benchmark": benchmark,
            "fees_assumption": fees_assumption or {},
            "broker_enabled": False,
        }
        payload["source_hash"] = source_hash or _payload_hash(payload)
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        self.initialize()
        with self._connect() as connection:
            existing = connection.execute(
                "SELECT payload FROM signals WHERE id=?", (signal_id,)
            ).fetchone()
            if existing is not None:
                if existing[0] != raw:
                    raise ValueError("immutable signal id already contains different evidence")
                return payload
            connection.execute(
                "INSERT INTO signals(id, symbol, known_at, payload) VALUES (?, ?, ?, ?)",
                (signal_id, payload["symbol"], payload["as_of"], raw),
            )
        return payload

    # Explicit alias used by integrations and tests.
    record_signal = freeze_signal

    def signals(self, symbol: str | None = None) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        with self._connect(read_only=True) as connection:
            rows = connection.execute(
                "SELECT payload FROM signals ORDER BY known_at, id"
            ).fetchall()
        values = [json.loads(row[0]) for row in rows]
        return [item for item in values if symbol is None or item["symbol"] == symbol.upper()]

    @staticmethod
    def _validate_bars(bars: list[HistoricalBar], symbol: str) -> None:
        if any(bar.symbol != symbol for bar in bars):
            raise ValueError("missing or mismatched forward bars")
        sessions = [bar.session for bar in bars]
        if sessions != sorted(set(sessions)):
            raise ValueError("forward bars must be unique and chronological")

    def evaluate(
        self,
        signal_id: str,
        bars: list[HistoricalBar],
        benchmark_bars: list[HistoricalBar] | None = None,
        horizons: tuple[int, ...] = _HORIZONS,
        cutoff: datetime | None = None,
    ) -> list[dict[str, Any]]:
        if not self.path.exists():
            raise ValueError("paper account not initialized")
        self.initialize()
        cutoff = cutoff or utc_now()
        if cutoff.tzinfo is None:
            raise ValueError("aware evaluation cutoff required")
        cutoff = cutoff.astimezone(UTC)
        with self._connect(read_only=True) as connection:
            row = connection.execute(
                "SELECT payload FROM signals WHERE id=?", (signal_id,)
            ).fetchone()
        if row is None:
            raise KeyError(signal_id)
        signal = json.loads(row[0])
        issued = datetime.fromisoformat(signal["issued_at"])
        if issued > cutoff:
            raise ValueError("future signal at evaluation cutoff")
        if not horizons or any(h not in _HORIZONS for h in horizons) or len(set(horizons)) != len(horizons):
            raise ValueError("unique horizons from T+5, T+20 and T+60 required")
        calendar = xcals.get_calendar("XNYS")
        signal_symbol = str(signal["symbol"])
        self._validate_bars(bars, signal_symbol)
        if benchmark_bars:
            self._validate_bars(benchmark_bars, str(signal["benchmark"]))
        # Preserve actual input observations so disjoint later batches can
        # advance the same signal. Revised prices fail closed rather than
        # rewriting history or changing a matured result.
        with self._connect() as connection:
            for bar in [*bars, *(benchmark_bars or [])]:
                if bar.known_at > cutoff or bar.observed_at > cutoff:
                    raise ValueError("future forward observation")
                if (
                    bar.data_quality in {DataQuality.MISSING, DataQuality.MODEL_INFERENCE}
                    or bar.currency != "USD" or bar.known_at < bar.observed_at
                    or bar.adjustment_policy == "NOT_APPLICABLE"
                    or not calendar.is_session(bar.session)
                    or bar.observed_at < calendar.session_close(bar.session).to_pydatetime()
                ):
                    raise ValueError("observed USD forward prices required on completed exchange sessions")
                raw_bar = bar.model_dump_json()
                key = (signal_id, bar.symbol, str(bar.session))
                previous = connection.execute(
                    "SELECT payload FROM observed_bars WHERE signal_id=? AND symbol=? AND session=?", key
                ).fetchone()
                if previous:
                    old = HistoricalBar.model_validate_json(previous[0])
                    economic = ("open", "high", "low", "close", "volume", "currency", "adjustment_policy", "data_quality")
                    if any(getattr(old, field) != getattr(bar, field) for field in economic):
                        raise ValueError("revised forward observation requires review")
                else:
                    HistoricalBar.model_validate(bar.model_dump())
                    connection.execute("INSERT INTO observed_bars VALUES (?, ?, ?, ?)", (*key, raw_bar))
            persisted = connection.execute(
                "SELECT payload FROM observed_bars WHERE signal_id=? ORDER BY session", (signal_id,)
            ).fetchall()
            all_bars = [HistoricalBar.model_validate_json(item[0]) for item in persisted]
            if len({bar.adjustment_policy for bar in all_bars}) > 1 or len(
                {bar.data_quality == DataQuality.FIXTURE for bar in all_bars}
            ) > 1:
                raise ValueError("incompatible forward price basis or evidence class")
        # A reference may predate the actual research decision. Never enter before issuance.
        eligible = [bar for bar in all_bars if bar.session > issued.date() and bar.known_at <= cutoff]
        forward = [bar for bar in eligible if bar.symbol == signal_symbol]
        benchmark_bars = [bar for bar in eligible if bar.symbol == signal["benchmark"]]
        expected = list(calendar.sessions_in_range(issued.date(), forward[-1].session)) if forward else []
        expected_dates = {item.date() for item in expected if item.date() > issued.date()}
        missing_sessions = expected_dates - {bar.session for bar in forward}
        entry = signal["entry_conditions"]
        trigger_price = entry.get("trigger_price")
        direction = signal["signal_direction"]
        triggered_index: int | None = None
        for index, bar in enumerate(forward):
            if (
                trigger_price is None
                or (direction == "BULLISH" and bar.high >= trigger_price)
                or (direction == "BEARISH" and bar.low <= trigger_price)
            ):
                triggered_index = index
                break
        outcomes: list[dict[str, Any]] = []
        fees = signal["fees_assumption"]
        fee_bps = float(fees.get("fee_bps", 0) or 0)
        slippage_bps = float(fees.get("slippage_bps", 0) or 0)
        if not 0 <= fee_bps <= 1000 or not 0 <= slippage_bps <= 1000:
            raise ValueError("fees_assumption bps must be in 0..1000")
        for horizon in horizons:
            target: HistoricalBar | None = None
            last_needed = triggered_index + horizon - 1 if triggered_index is not None else len(forward)
            if missing_sessions and (
                last_needed >= len(forward) or min(missing_sessions) <= forward[last_needed].session
            ):
                outcome = {
                    "signal_id": signal_id, "horizon": f"T+{horizon}",
                    "status": "INSUFFICIENT_DATA", "qualified": False,
                    "diagnostics": ["missing exchange sessions; late data may advance evaluation"],
                    "broker_enabled": False,
                }
            elif triggered_index is None:
                outcome = {
                    "signal_id": signal_id,
                    "horizon": f"T+{horizon}",
                    "status": "NOT_TRIGGERED" if forward else "INSUFFICIENT_DATA",
                    "qualified": False,
                    "broker_enabled": False,
                }
            elif len(forward) <= triggered_index + horizon - 1:
                outcome = {
                    "signal_id": signal_id,
                    "horizon": f"T+{horizon}",
                    "status": "HOLDING" if forward else "INSUFFICIENT_DATA",
                    "qualified": False,
                    "broker_enabled": False,
                }
            else:
                target = forward[triggered_index + horizon - 1]
                entry_bar = forward[triggered_index]
                direction_sign = 1 if direction != "BEARISH" else -1
                # Stop-like trigger: a gap through the trigger is observed at the worse open.
                raw_entry = entry_bar.open
                if trigger_price is not None:
                    raw_entry = (max if direction_sign > 0 else min)(entry_bar.open, float(trigger_price))
                entry_price = raw_entry * (1 + direction_sign * slippage_bps / 10_000)
                exit_price = target.close * (1 - direction_sign * slippage_bps / 10_000)
                gross = direction_sign * (target.close / raw_entry - 1)
                fee_return = (1 + exit_price / entry_price) * fee_bps / 10_000
                net = direction_sign * (exit_price / entry_price - 1) - fee_return
                benchmark_return = None
                if benchmark_bars:
                    matching = {bar.session: bar for bar in benchmark_bars}
                    b_entry = matching.get(entry_bar.session)
                    b_target = matching.get(target.session)
                    if b_entry and b_target and raw_entry == entry_bar.open:
                        benchmark_return = b_target.close / b_entry.open - 1
                outcome = {
                    "signal_id": signal_id,
                    "horizon": f"T+{horizon}",
                    "status": "AT_HORIZON",
                    "qualified": True,
                    "methodology": "NEXT_SESSION_OPEN_OR_STOP_THROUGH_GAP_V2",
                    "interpretation": "Underlying price observation" if direction == "NEUTRAL"
                    else "Directional paper diagnostic, no actual fills or borrow model",
                    "data_quality": sorted({bar.data_quality.value for bar in forward[triggered_index:last_needed + 1]}),
                    "adjustment_policy": entry_bar.adjustment_policy,
                    "fee_return_deduction": fee_return,
                    "benchmark_status": "ALIGNED_OPEN_TO_CLOSE" if benchmark_return is not None
                    else "INTRADAY_TRIGGER_TIME_UNAVAILABLE" if raw_entry != entry_bar.open
                    else "MISSING_BENCHMARK_ENDPOINTS",
                    "entry_session": str(entry_bar.session),
                    "target_session": str(target.session),
                    "entry_price": entry_price,
                    "exit_price": exit_price,
                    "gross_return": gross,
                    "fees_assumption": fees,
                    "net_return": net,
                    "benchmark": signal["benchmark"],
                    "benchmark_return": benchmark_return,
                    "excess_return": None if benchmark_return is None else net - benchmark_return,
                    "broker_enabled": False,
                }
            outcome = {
                **outcome,
                "source_hash": signal["source_hash"],
                "observed_at": _iso(
                    target.observed_at if target is not None else cutoff
                ),
            }
            raw = json.dumps(outcome, sort_keys=True, separators=(",", ":"), allow_nan=False)
            with self._connect() as connection:
                existing = connection.execute(
                    "SELECT payload FROM mature_outcomes WHERE id=?", (f"{signal_id}:{horizon}",)
                ).fetchone()
                existing_payload = json.loads(existing[0]) if existing else None
                if existing_payload and existing_payload.get("status") == "AT_HORIZON":
                    # A mature result is immutable. Re-evaluating with a
                    # different data batch cannot silently replace it.
                    comparable = {k: v for k, v in outcome.items() if k != "observed_at"}
                    prior = {k: v for k, v in existing_payload.items() if k != "observed_at"}
                    if outcome["status"] == "AT_HORIZON" and prior.get("methodology") == outcome.get("methodology") and prior != comparable:
                        raise ValueError("immutable outcome conflict")
                elif outcome["status"] == "AT_HORIZON":
                    connection.execute(
                        "INSERT INTO mature_outcomes(id, signal_id, qualified, payload) VALUES (?, ?, ?, ?)",
                        (f"{signal_id}:{horizon}", signal_id, int(outcome["qualified"]), raw),
                    )
                else:
                    observation_id = _payload_hash(
                        {"signal_id": signal_id, "horizon": horizon, "payload": {k: v for k, v in outcome.items() if k != "observed_at"}}
                    )
                    connection.execute(
                        "INSERT OR IGNORE INTO observations(id, signal_id, horizon, observed_at, payload) VALUES (?, ?, ?, ?, ?)",
                        (observation_id, signal_id, f"T+{horizon}", outcome["observed_at"], raw),
                    )
            if existing_payload and existing_payload.get("status") == "AT_HORIZON":
                outcome = existing_payload
            outcomes.append(outcome)
        return outcomes

    def observations(self, signal_id: str | None = None) -> list[dict[str, Any]]:
        """Return append-only pending/diagnostic observations, including legacy rows."""
        if not self.path.exists():
            return []
        self.initialize()
        with self._connect(read_only=True) as connection:
            rows = connection.execute(
                "SELECT payload FROM observations ORDER BY observed_at, id"
            ).fetchall()
        values = [json.loads(item[0]) for item in rows]
        return [
            item for item in values
            if signal_id is None or item.get("signal_id") == signal_id
        ]

    def outcomes(self, signal_id: str | None = None) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        self.initialize()
        with self._connect(read_only=True) as connection:
            rows = connection.execute("SELECT payload FROM mature_outcomes ORDER BY id").fetchall()
        values = [json.loads(item[0]) for item in rows]
        # New writes only place mature observations here. Legacy pending rows
        # remain readable through observations() for compatibility.
        values = [item for item in values if item.get("status") == "AT_HORIZON"]
        return [item for item in values if signal_id is None or item["signal_id"] == signal_id]
