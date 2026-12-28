"""Optional PyPortfolioOpt adapter with explicit input and evidence labels."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import date
from importlib.metadata import PackageNotFoundError, version
from typing import Any


def _finite_number(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


class PyPortfolioOptAdapter:
    """Run only the mature optimizer when the optional package is installed."""

    framework = "PyPortfolioOpt"
    license = "MIT"

    @staticmethod
    def status() -> dict[str, Any]:
        try:
            installed = version("PyPortfolioOpt")
        except PackageNotFoundError:
            installed = None
        return {
            "framework": "PyPortfolioOpt",
            "version": installed,
            "adapter_present": True,
            "status": "INSTALLED" if installed else "ADAPTER_PRESENT",
            "license": "MIT",
            "capabilities": ["COVARIANCE", "MIN_VOLATILITY", "BOUNDED_WEIGHTS", "RISK_ESTIMATE"],
            "diagnostics": []
            if installed
            else ["optional dependency is not installed; no optimization call made"],
        }

    def optimize_min_volatility(
        self,
        prices: Mapping[str, Sequence[float]],
        dates: Sequence[date],
        *,
        lower_bound: float = 0.0,
        upper_bound: float = 1.0,
        data_quality: str = "MISSING",
        source_references: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        if not (
            _finite_number(lower_bound)
            and _finite_number(upper_bound)
            and 0 <= lower_bound <= upper_bound <= 1
        ):
            raise ValueError("weight bounds must satisfy 0 <= lower <= upper <= 1")
        assets = tuple(prices)
        if len(assets) < 2 or len(set(assets)) != len(assets):
            raise ValueError("at least two distinct assets in fixed order are required")
        if len(assets) * lower_bound > 1 + 1e-12 or len(assets) * upper_bound < 1 - 1e-12:
            raise ValueError("infeasible weight bounds for a fully invested portfolio")
        rows = [list(prices[asset]) for asset in assets]
        if len(dates) < 3 or any(len(row) != len(dates) for row in rows):
            raise ValueError(
                "each asset needs the same dated price history with at least three observations"
            )
        if any(type(day) is not date for day in dates) or any(
            right <= left for left, right in zip(dates[:-1], dates[1:], strict=True)
        ):
            raise ValueError("dates must be unique and ordered calendar dates")
        for row in rows:
            if any(not _finite_number(value) or value <= 0 for value in row):
                raise ValueError("prices must be finite positive numeric observations")
        try:
            import pandas as pd
            from pypfopt import EfficientFrontier, expected_returns, risk_models
        except (ImportError, ModuleNotFoundError):
            return {
                "status": "NOT_INSTALLED",
                "acceptance": "NOT_COMPUTED",
                "assets": list(assets),
                "diagnostics": [
                    "PyPortfolioOpt is an optional dependency; install the portfolio extra to compute"
                ],
            }
        frame = pd.DataFrame(
            {asset: row for asset, row in zip(assets, rows, strict=True)},
            index=pd.to_datetime(list(dates)),
        )
        mu: Any = expected_returns.mean_historical_return(frame)
        covariance: Any = risk_models.sample_cov(frame)
        if not all(math.isfinite(v) for v in mu) or not all(
            math.isfinite(v) for v in covariance.to_numpy().flat
        ):
            raise ValueError("nonfinite estimated returns or covariance")
        optimizer = EfficientFrontier(mu, covariance, weight_bounds=(lower_bound, upper_bound))
        optimizer.min_volatility()
        # Default clean_weights rounds to five decimals and zeros small positions.
        # Preserve narrow positive bounds and reject infeasible solver output.
        weights: Any = optimizer.clean_weights(cutoff=1e-12, rounding=12)
        if (
            set(weights) != set(assets)
            or any(not lower_bound - 1e-9 <= w <= upper_bound + 1e-9 for w in weights.values())
            or abs(sum(weights.values()) - 1.0) > 1e-8
        ):
            raise ValueError("optimizer weights violate bounds or budget")
        performance: Any = optimizer.portfolio_performance(risk_free_rate=0.0)
        if not all(math.isfinite(v) for v in performance[:2]):
            raise ValueError("nonfinite portfolio return or volatility")
        sharpe = float(performance[2]) if math.isfinite(performance[2]) else None
        return {
            "status": "COMPUTED",
            "acceptance": data_quality,
            "framework": "PyPortfolioOpt",
            "version": self.status()["version"],
            "assets": list(assets),
            "date_start": dates[0].isoformat(),
            "date_end": dates[-1].isoformat(),
            "observation_count": len(dates),
            "weights": {asset: float(weights[asset]) for asset in assets},
            "covariance": {
                left: {right: float(covariance.loc[left, right]) for right in assets}
                for left in assets
            },
            "portfolio_performance": {
                "expected_return": float(performance[0]),
                "volatility": float(performance[1]),
                "sharpe_ratio": sharpe,
            },
            "data_quality": data_quality,
            "source_references": source_references or {},
            "limitations": [
                "historical optimization is descriptive and not a future-return forecast",
                "corporate-action and point-in-time qualification remains the responsibility of the input dataset",
            ],
        }
