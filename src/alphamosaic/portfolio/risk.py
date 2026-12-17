"""Risk filters and review-only sizing; no order generation."""

import math
from datetime import datetime
from typing import Any

import numpy as np

from alphamosaic.core.contracts import DataBatch, DataQuality, RiskAssessment, Status
from alphamosaic.data.validation import validate_batch


def assess_risk(symbol: str, factors: dict[str, float | None]) -> RiskAssessment:
    flags: list[str] = []
    volatility = factors.get("volatility_63d")
    liquidity = factors.get("liquidity_20d_usd")
    drawdown = factors.get("max_drawdown")
    if volatility is None or liquidity is None or drawdown is None:
        flags.append("MISSING_RISK_INPUT")
    elif (
        not all(math.isfinite(x) for x in (volatility, liquidity, drawdown))
        or volatility < 0
        or liquidity < 0
        or not -1 <= drawdown <= 0
    ):
        flags.append("INVALID_RISK_INPUT")
    if liquidity is not None and liquidity < 2_000_000:
        flags.append("ILLIQUID")
    if volatility is not None and volatility > 1:
        flags.append("EXTREME_VOLATILITY")
    if drawdown is not None and drawdown < -0.5:
        flags.append("DEEP_DRAWDOWN")
    return RiskAssessment(
        symbol=symbol,
        review_allowed=not flags,
        flags=flags,
        maximum_review_weight=min(0.05, 0.01 / volatility)
        if not flags and volatility and volatility > 0
        else 0,
    )


def assess_weights(weights: dict[str, float], maximum: float = 0.10) -> list[str]:
    if not 0 < maximum <= 1:
        raise ValueError("invalid maximum weight")
    if any(not math.isfinite(value) or value < 0 for value in weights.values()):
        raise ValueError("finite long-only weights required")
    flags = [f"CONCENTRATION:{symbol}" for symbol, weight in weights.items() if weight > maximum]
    if sum(weights.values()) > 1 + 1e-9:
        flags.append("LEVERAGE_NOT_ALLOWED")
    return flags


def portfolio_snapshot(batches: dict[str, DataBatch], cutoff: datetime) -> dict[str, Any]:
    """Trailing 63-session equal-weight risk attribution without fitting or filling data."""
    symbols = sorted(batches)
    blocked = {"status": "BLOCKED", "symbols": symbols, "broker_enabled": False}
    if not symbols:
        return {**blocked, "diagnostics": ["EMPTY_PORTFOLIO"]}
    failures = {}
    for symbol, batch in batches.items():
        flags = validate_batch(batch.identity, batch.bars, cutoff, purpose="PRICE_FACTORS")
        if batch.status != Status.OK:
            flags.append(batch.status.value)
        if not batch.identity or batch.identity.symbol != symbol:
            flags.append("PORTFOLIO_IDENTITY_MISMATCH")
        if any(
            bar.data_quality in {DataQuality.MODEL_INFERENCE, DataQuality.MISSING}
            or bar.known_at < bar.observed_at
            or bar.adjustment_policy == "NOT_APPLICABLE"
            for bar in batch.bars
        ):
            flags.append("INVALID_OBSERVATION")
        if flags:
            failures[symbol] = flags
    if failures:
        return {**blocked, "diagnostics": ["INVALID_PORTFOLIO_INPUT"], "failures": failures}
    windows = [batches[s].bars[-64:] for s in symbols]
    sessions = [bar.session for bar in windows[0]]
    if any([bar.session for bar in rows] != sessions for rows in windows):
        return {**blocked, "diagnostics": ["UNALIGNED_SESSIONS"]}
    if len({(rows[-1].adjustment_policy, rows[-1].data_quality) for rows in windows}) != 1:
        return {**blocked, "diagnostics": ["INCOMPATIBLE_PRICE_SERIES"]}
    prices = np.array([[bar.close for bar in rows] for rows in windows])
    returns = prices[:, 1:] / prices[:, :-1] - 1
    weights = np.full(len(symbols), 1 / len(symbols))
    covariance = np.atleast_2d(np.cov(returns, ddof=1)) * 252
    sigmas = np.sqrt(np.diag(covariance))
    variance = max(0.0, float(weights @ covariance @ weights))
    sigma = math.sqrt(variance)
    # Signed Euler shares sum to one when variance is positive. Hedges may contribute negatively.
    shares = weights * (covariance @ weights) / variance if sigma > 1e-12 else None
    correlation = {
        left: {
            right: float(np.clip(covariance[i, j] / (sigmas[i] * sigmas[j]), -1, 1))
            if min(sigmas[i], sigmas[j]) > 1e-12
            else None
            for j, right in enumerate(symbols)
        }
        for i, left in enumerate(symbols)
    }
    # No daily rebalancing assumption in the stress windows: start at equal dollar exposure.
    nav = weights @ (prices / prices[:, :1])
    drawdowns = nav / np.maximum.accumulate(nav) - 1
    five_session = weights @ (prices[:, 5:] / prices[:, :-5] - 1)
    worst = int(np.argmin(five_session))
    return {
        "status": "COMPUTED",
        "symbols": symbols,
        "broker_enabled": False,
        "cutoff": cutoff.isoformat(),
        "data_quality": windows[0][-1].data_quality.value,
        "adjustment_policy": windows[0][-1].adjustment_policy,
        "start": sessions[0].isoformat(),
        "end": sessions[-1].isoformat(),
        "observations": len(sessions) - 1,
        "weights": {s: float(weights[i]) for i, s in enumerate(symbols)},
        "annualized_volatility": sigma,
        "asset_volatility": {s: float(sigmas[i]) for i, s in enumerate(symbols)},
        "variance_contribution": {
            s: float(shares[i]) if shares is not None else None for i, s in enumerate(symbols)
        },
        "correlation": correlation,
        "diversification_ratio": float(weights @ sigmas) / sigma if sigma > 1e-12 else None,
        "buy_and_hold_max_drawdown": float(drawdowns.min()),
        "worst_5_session_window": {
            "start": sessions[worst].isoformat(),
            "end": sessions[worst + 5].isoformat(),
            "return": float(five_session[worst]),
        },
        "methodology": "Equal-weight sample covariance of simple returns, annualized by 252 sessions. "
        "Stress windows start equally weighted and drift without rebalancing. "
        "Historical price diagnostics exclude trading costs and do not predict future risk.",
    }
