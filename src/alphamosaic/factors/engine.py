"""Deterministic research factors; scores have no probability interpretation."""

import math
from datetime import date, datetime

import numpy as np

from alphamosaic.core.contracts import CompanyFundamentals, DataQuality, HistoricalBar


def _valid_prices(bars: list[HistoricalBar], cutoff: datetime | None) -> bool:
    """Validate factor inputs even when the engine is called without the scanner."""
    sessions = [bar.session for bar in bars]
    return (
        bool(bars)
        and sessions == sorted(set(sessions))
        and bool(bars[0].symbol)
        and bars[0].currency == "USD"
        and bars[0].adjustment_policy != "NOT_APPLICABLE"
        and all(
            bar.symbol == bars[0].symbol
            and bar.currency == bars[0].currency
            and bar.adjustment_policy == bars[0].adjustment_policy
            and bar.data_quality not in {DataQuality.MISSING, DataQuality.MODEL_INFERENCE}
            and (bar.data_quality == DataQuality.FIXTURE)
            == (bars[0].data_quality == DataQuality.FIXTURE)
            and bar.known_at >= bar.observed_at
            and (cutoff is None or bar.known_at <= cutoff)
            and math.isfinite(bar.close)
            and bar.close > 0
            and (bar.volume is None or (math.isfinite(bar.volume) and bar.volume >= 0))
            for bar in bars
        )
    )


def _aligned_reference(
    prices: list[HistoricalBar],
    benchmark: list[HistoricalBar],
    symbol: str,
    cutoff: datetime | None,
) -> dict[date, float]:
    rows = [bar for bar in benchmark if prices[-64].session <= bar.session <= prices[-1].session]
    if not _valid_prices(rows, cutoff):
        return {}
    fixture = prices[-1].data_quality == DataQuality.FIXTURE
    if (
        rows[0].adjustment_policy != prices[-1].adjustment_policy
        or (rows[0].data_quality == DataQuality.FIXTURE) != fixture
        or (not fixture and rows[0].symbol != symbol)
    ):
        return {}
    return {bar.session: bar.close for bar in rows}


class FactorEngine:
    def calculate(
        self,
        bars: list[HistoricalBar],
        benchmark: list[HistoricalBar],
        fundamentals: CompanyFundamentals | None = None,
        qqqm: list[HistoricalBar] | None = None,
        research_cutoff: datetime | None = None,
    ) -> dict[str, float | None]:
        if len(bars) < 65:
            raise ValueError("at least 65 sessions required")
        if research_cutoff is not None and research_cutoff.utcoffset() is None:
            raise ValueError("aware research cutoff required")
        if not _valid_prices(bars, research_cutoff):
            raise ValueError("chronological, observed and cutoff-valid USD prices required")
        close = np.array([bar.close for bar in bars], dtype=float)
        volume = (
            np.array([bar.volume for bar in bars[-20:]], dtype=float)
            if all(bar.volume is not None for bar in bars[-20:])
            else None
        )
        returns = close[1:] / close[:-1] - 1
        relative = None
        # Point-in-time benchmark alignment: observations after the security's
        # last session are excluded even when a caller supplied a longer list.
        reference = _aligned_reference(bars, benchmark, "SPY", research_cutoff)
        first, last = bars[-64].session, bars[-1].session
        required_dates = [bar.session for bar in bars[-64:]]
        if all(day in reference for day in required_dates):
            relative = float(close[-1] / close[-64] - reference[last] / reference[first])
        q_reference = _aligned_reference(bars, qqqm or [], "QQQM", research_cutoff)
        q_relative = None
        if all(day in q_reference for day in required_dates):
            q_relative = float(close[-1] / close[-64] - q_reference[last] / q_reference[first])

        def fundamental(name: str) -> float | None:
            if fundamentals is None or (
                fundamentals.symbol != bars[-1].symbol
                or fundamentals.currency != bars[-1].currency
                or fundamentals.data_quality in {DataQuality.MISSING, DataQuality.MODEL_INFERENCE}
                or (fundamentals.data_quality == DataQuality.FIXTURE)
                != (bars[-1].data_quality == DataQuality.FIXTURE)
                or (research_cutoff is not None and fundamentals.known_at > research_cutoff)
            ):
                return None
            value = getattr(fundamentals, name)
            field = fundamentals.field_evidence.get(name)
            if field is not None and (
                field.known_at.utcoffset() is None
                or field.known_at > fundamentals.known_at
                or field.value != value
            ):
                return None
            return value if value is not None and math.isfinite(value) else None

        quality = fundamental("return_on_equity")
        pe = fundamental("pe_ratio")
        benchmark_window = [reference.get(bar.session) for bar in bars[-60:]]
        benchmark_window = [value for value in benchmark_window if value is not None]
        market_regime = None
        if len(benchmark_window) >= 60:
            market_regime = (
                1.0 if benchmark_window[-1] >= float(np.mean(benchmark_window)) else -1.0
            )
        volume_ratio = (
            float(np.mean(volume[-5:]) / np.mean(volume[-20:]))
            if volume is not None and np.mean(volume[-20:]) > 0
            else None
        )
        volatility_20d = (
            float(np.std(returns[-20:], ddof=1) * np.sqrt(252)) if len(returns) >= 20 else None
        )
        return {
            "momentum_21d": float(close[-1] / close[-22] - 1),
            "momentum_63d": float(close[-1] / close[-64] - 1),
            "relative_strength_spy_63d": relative,
            "relative_strength_qqqm_63d": q_relative,
            "trend_20_60": float(np.mean(close[-20:]) / np.mean(close[-60:]) - 1),
            "volume_change_5_20": float(np.mean(volume[-5:]) / np.mean(volume[-20:]) - 1)
            if volume is not None and np.mean(volume[-20:]) > 0
            else None,
            # Canonical aliases consumed by opportunity archetypes. The
            # original fields remain for backwards compatibility.
            "volume_ratio": volume_ratio,
            "volatility_20d": volatility_20d,
            # 1 = benchmark above its 60-session mean, -1 = below, None when
            # no sufficiently complete, date-aligned benchmark exists.
            "market_regime": market_regime,
            "volatility_63d": float(np.std(returns[-63:], ddof=1) * np.sqrt(252)),
            "max_drawdown": float(np.min(close / np.maximum.accumulate(close) - 1)),
            "liquidity_20d_usd": float(np.mean(close[-20:] * volume))
            if volume is not None
            else None,
            "quality_roe": quality,
            "growth_revenue": fundamental("revenue_growth"),
            "value_earnings_yield": 1 / pe if pe is not None and pe > 0 else None,
        }
