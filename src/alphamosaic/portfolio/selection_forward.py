"""One locked basket observed from a later verified study. No account or order state."""

from datetime import datetime
from math import isfinite
from typing import Any

import exchange_calendars as xcals

from alphamosaic.core.contracts import DataBatch, DataQuality, Status
from alphamosaic.data.validation import completed_session, validate_batch


def _identity(batch: DataBatch, symbol: str, cutoff: datetime) -> tuple[str, str, str]:
    identity = batch.identity
    if (
        identity is None
        or identity.symbol != symbol
        or batch.status != Status.OK
        or identity.security_type != ("ETF" if symbol == "SPY" else "STOCK")
        or validate_batch(
            identity,
            batch.bars,
            cutoff,
            purpose=("PRICE_BENCHMARK" if symbol == "SPY" else "PRICE_FACTORS"),
        )
        or any(
            b.symbol != symbol
            or b.data_quality not in {DataQuality.REAL, DataQuality.HISTORICAL, DataQuality.DELAYED}
            or b.known_at > cutoff
            or b.as_of > cutoff
            for b in batch.bars
        )
        or len({(b.source, b.adjustment_policy) for b in batch.bars}) != 1
        or batch.bars[-1].adjustment_policy in {"UNKNOWN", "NOT_APPLICABLE"}
    ):
        raise ValueError("unsupported forward identity, dates or price basis")
    return identity.exchange, batch.bars[-1].source, batch.bars[-1].adjustment_policy


def _sessions(issued_at: datetime) -> list[Any]:
    calendar = xcals.get_calendar("XNYS")
    day = calendar.date_to_session(issued_at.date(), direction="next")
    if calendar.session_open(day).to_pydatetime() <= issued_at:
        day = calendar.next_session(day)
    return [calendar.session_offset(day, i) for i in range(63)]


def freeze_basket(
    weights: dict[str, float],
    universe: list[str],
    batches: dict[str, DataBatch],
    cutoff: datetime,
    issued_at: datetime,
    fee_bps: float,
    slippage_bps: float,
) -> dict[str, Any]:
    """Only called at explicit study creation. A saved price scenario cannot start a clock."""
    if (
        issued_at.utcoffset() is None
        or issued_at < cutoff
        or completed_session(issued_at) != completed_session(cutoff)
    ):
        raise ValueError("stale study at issue")
    if not weights or not set(weights) <= set(universe) or "SPY" in universe:
        raise ValueError("missing selection or benchmark in stock universe")
    if any(not 0 < x <= 1 for x in weights.values()) or abs(sum(weights.values()) - 1) > 1e-9:
        raise ValueError("invalid frozen weights")
    if not all(0 <= cost <= 1000 for cost in (fee_bps, slippage_bps)):
        raise ValueError("invalid frozen costs")
    keys = {s: list(_identity(batches[s], s, cutoff)) for s in [*universe, "SPY"]}
    if len({k[2] for k in keys.values()}) != 1:
        raise ValueError("mixed adjustment policy")
    sessions = _sessions(issued_at)
    return {
        "status": "PENDING_HORIZON",
        "issued_at": issued_at.isoformat(),
        "entry_session": sessions[0].date().isoformat(),
        "end_session": sessions[-1].date().isoformat(),
        "sessions": 63,
        "weights": weights,
        "identities": keys,
        "fee_bps": fee_bps,
        "slippage_bps": slippage_bps,
        "return": None,
        "method": "BUY_HOLD_NEXT_OPEN_TO_63RD_CLOSE_FRACTIONAL_ROUND_TRIP",
    }


def check_basket(
    anchor: dict[str, Any],
    original: dict[str, DataBatch],
    followup: dict[str, Any] | None,
    batches: dict[str, DataBatch] | None,
) -> dict[str, Any]:
    """Compare with exact calendar windows. Never use a rolling substitute entry."""
    common = {
        "section": "forward",
        "run_id": anchor["run_id"],
        "broker_enabled": False,
        "alpha_status": "NO_DEMONSTRATED_ALPHA",
        "return": None,
        "evidence_refs": ["study.json#/selection_forward"],
    }
    plan = anchor.get("selection_forward")
    if not plan or plan.get("status") != "PENDING_HORIZON":
        return {**common, "status": "NOT_FROZEN"}
    params = anchor["parameters"]
    if anchor["acceptance"] != "REAL_DATA" or not anchor["freeze_requested"]:
        raise ValueError("invalid forward origin")
    issued = datetime.fromisoformat(plan["issued_at"])
    expected = freeze_basket(
        anchor["selection"]["weights"],
        anchor["universe"],
        original,
        datetime.fromisoformat(anchor["cutoff"]),
        issued,
        params["fee_bps"],
        params["slippage_bps"],
    )
    if plan != expected:
        raise ValueError("forward origin mismatch")
    public = {k: v for k, v in plan.items() if k != "identities"}
    context = {**common, **public}
    if followup is None or batches is None:
        return context
    cutoff = datetime.fromisoformat(followup["cutoff"])
    context["followup_run_id"] = followup["run_id"]
    if (
        cutoff <= issued
        or anchor["run_id"] == followup["run_id"]
        or followup["acceptance"] != "REAL_DATA"
        or sorted(anchor["universe"]) != sorted(followup["universe"])
    ):
        raise ValueError("later real study with the same universe required")
    sessions = _sessions(issued)
    calendar = xcals.get_calendar("XNYS")
    if cutoff < calendar.session_close(sessions[-1]).to_pydatetime():
        return context
    dates = [day.date() for day in sessions]
    gross = {}
    for symbol, key in plan["identities"].items():
        batch = batches[symbol]
        if list(_identity(batch, symbol, cutoff)) != key:
            raise ValueError("provider, basis or exchange changed")
        rows = [bar for bar in batch.bars if dates[0] <= bar.session <= dates[-1]]
        if [bar.session for bar in rows] != dates:
            raise ValueError("incomplete forward observation")
        if any(
            bar.observed_at != calendar.session_close(day).to_pydatetime()
            or not issued < bar.observed_at <= bar.known_at <= cutoff
            for day, bar in zip(sessions, rows, strict=True)
        ):
            raise ValueError("invalid forward timing")
        if any(not bar.volume for bar in (rows[0], rows[-1])):
            raise ValueError("entry or exit liquidity unobserved")
        gross[symbol] = rows[-1].close / rows[0].open
        if not isfinite(gross[symbol]):
            raise ValueError("invalid price relative")
    cost = (plan["fee_bps"] + plan["slippage_bps"]) / 10000
    multiplier = (1 - cost) / (1 + cost)
    net = sum(gross[s] * v for s, v in plan["weights"].items()) * multiplier - 1
    equal = sum(gross[s] / len(anchor["universe"]) for s in anchor["universe"]) * multiplier - 1
    market = gross["SPY"] - 1
    if not all(isfinite(x) for x in (net, equal, market)):
        raise ValueError("invalid forward comparison")
    return {
        **context,
        "status": "OBSERVED_DIAGNOSTIC",
        "return": net,
        "spy_return": market,
        "equal_return": equal,
        "excess_spy": net - market,
        "excess_equal": net - equal,
        "basis": plan["identities"]["SPY"][2],
        "qualified": False,
        "limitations": [
            "Single locked basket. No fills or account returns.",
            "Revised prices and corporate actions are not independently verified.",
        ],
    }
