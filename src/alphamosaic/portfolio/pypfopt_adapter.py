"""Optional PyPortfolioOpt adapter with explicit input and evidence labels."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from importlib.metadata import PackageNotFoundError, version
from typing import Any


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
            "diagnostics": [] if installed else ["optional dependency is not installed; no optimization call made"],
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
        if not 0 <= lower_bound <= upper_bound <= 1:
            raise ValueError("weight bounds must satisfy 0 <= lower <= upper <= 1")
        assets = tuple(prices)
        if len(assets) < 2 or len(set(assets)) != len(assets):
            raise ValueError("at least two distinct assets in fixed order are required")
        rows = [list(prices[asset]) for asset in assets]
        if not dates or any(len(row) != len(dates) for row in rows) or len(dates) < 3:
            raise ValueError("each asset needs the same dated price history with at least three observations")
        for row in rows:
            if any(not isinstance(value, (int, float)) or value <= 0 for value in row):
                raise ValueError("prices must be finite positive numeric observations")
        try:
            import pandas as pd
            from pypfopt import EfficientFrontier, expected_returns, risk_models
        except (ImportError, ModuleNotFoundError):
            return {
                "status": "NOT_INSTALLED",
                "acceptance": "NOT_COMPUTED",
                "assets": list(assets),
                "diagnostics": ["PyPortfolioOpt is an optional dependency; install the portfolio extra to compute"],
            }
        frame = pd.DataFrame({asset: row for asset, row in zip(assets, rows, strict=True)}, index=pd.to_datetime(list(dates)))
        if frame.index.has_duplicates or not frame.index.is_monotonic_increasing:
            raise ValueError("dates must be unique and ordered")
        mu: Any = expected_returns.mean_historical_return(frame)
        covariance: Any = risk_models.sample_cov(frame)
        optimizer = EfficientFrontier(mu, covariance, weight_bounds=(lower_bound, upper_bound))
        optimizer.min_volatility()
        weights: Any = optimizer.clean_weights()
        performance: Any = optimizer.portfolio_performance(risk_free_rate=0.0)
        return {
            "status": "COMPUTED",
            "acceptance": data_quality,
            "framework": "PyPortfolioOpt",
            "version": self.status()["version"],
            "assets": list(assets),
            "date_start": dates[0].isoformat(),
            "date_end": dates[-1].isoformat(),
            "observation_count": len(dates),
            "weights": {asset: float(weights.get(asset, 0.0)) for asset in assets},
            "covariance": {
                left: {right: float(covariance.loc[left, right]) for right in assets}
                for left in assets
            },
            "portfolio_performance": {
                "expected_return": float(performance[0]),
                "volatility": float(performance[1]),
                "sharpe_ratio": float(performance[2]),
            },
            "data_quality": data_quality,
            "source_references": source_references or {},
            "limitations": [
                "historical optimization is descriptive and not a future-return forecast",
                "corporate-action and point-in-time qualification remains the responsibility of the input dataset",
            ],
        }
