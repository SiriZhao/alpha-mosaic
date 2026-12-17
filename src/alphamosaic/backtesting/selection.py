"""Cross-sectional decisions using a trailing price window and dated original filings."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np

from alphamosaic.backtesting.models import ReplayConfig, TargetAllocation
from alphamosaic.core.contracts import AnnualFiling
from alphamosaic.portfolio.construction import constrain_weights

BUFFERED = frozenset({"filing_strength_buffer", "earnings_core_buffer"})
FILING_SELECTORS = frozenset({"filing_strength", "earnings_core"}) | BUFFERED
SELECTORS = FILING_SELECTORS | {"price_strength"}
_NY = ZoneInfo("America/New_York")


@dataclass(frozen=True)
class Selection:
    target: TargetAllocation
    ranked: list[dict[str, Any]]
    excluded: dict[str, str]
    buffer: dict[str, Any] | None = None

    def report(self) -> dict[str, Any]:
        return {
            "status": "RANKED" if self.target.weights else "INSUFFICIENT_COVERAGE",
            "decision_at": self.target.decision_at.isoformat(),
            "weights": self.target.weights,
            "ranked": self.ranked,
            "excluded": self.excluded,
            "basis": "RESEARCH_RANK_NOT_RETURN_PROBABILITY",
            **({"buffer": self.buffer} if self.buffer is not None else {}),
        }


def _available(filings: Iterable[AnnualFiling], at: datetime) -> dict[str, list[AnnualFiling]]:
    available: dict[str, list[AnnualFiling]] = {}
    day = at.astimezone(_NY).date()
    for row in filings:
        if row.known_at <= at and (day - row.filed).days <= 460 and (day - row.period).days <= 550:
            available.setdefault(row.symbol, []).append(row)
    return available


def rank_units(values: np.ndarray) -> np.ndarray:
    """Integer numerators preserve mathematical ties until after aggregation."""
    if values.ndim != 2 or not len(values) or not np.isfinite(values).all():
        raise ValueError("finite nonempty features required")
    result = np.empty_like(values, dtype=np.int64)
    for j, col in enumerate(values.T):
        ordered = np.sort(col)
        lo = np.searchsorted(ordered, col)
        hi = np.searchsorted(ordered, col, side="right")
        result[:, j] = lo + hi - len(col)
    return result


def midranks(values: np.ndarray) -> np.ndarray:
    """Column-wise signed midranks in [-1,1]."""
    return rank_units(values) / len(values)


def retained(ranking: list[str], prior: set[str], count: int) -> list[str]:
    """Re-select with a single pre-fixed 50% rank buffer. Prior means targets, not fills."""
    if not 0 <= count <= len(ranking) or len(set(ranking)) != len(ranking):
        raise ValueError("inconsistent target count or rank")
    band = ranking[: count + (count + 1) // 2]
    keep = [name for name in band if name in prior]
    return (keep + [name for name in ranking if name not in keep])[:count]


def select(
    closes: Mapping[str, Sequence[float]],
    filings: Iterable[AnnualFiling],
    at: datetime,
    config: ReplayConfig,
    name: str,
    *,
    prior_target: Iterable[str] = (),
) -> Selection:
    """Caller supplies only the decision-date universe and bars through that close."""
    if name not in SELECTORS or at.utcoffset() is None:
        raise ValueError("registered selector and aware decision time required")
    buffered = name in BUFFERED
    name = name.removesuffix("_buffer")
    available = _available(filings, at) if name in FILING_SELECTORS else {}
    excluded: dict[str, str] = {}
    rows: list[dict[str, Any]] = []
    features = []
    issuers = set()
    for symbol in sorted(closes):
        window = closes[symbol][-126:]
        if len(window) < 126:
            excluded[symbol] = "NEED_126_CONSECUTIVE_CLOSES"
            continue
        prices = np.asarray(window, dtype=float)
        if prices.shape != (126,) or not np.isfinite(prices).all() or (prices <= 0).any():
            raise ValueError("positive finite closes required")
        trend = float(prices[-22]) / float(prices[0]) - 1
        item: dict[str, Any] = {"symbol": symbol, "momentum_125_skip_21": trend}
        factors = [trend]
        if name in FILING_SELECTORS:
            eligible = available.get(symbol, [])
            if not eligible:
                excluded[symbol] = "NO_ELIGIBLE_10K"
                continue
            latest = max(r.period for r in eligible)
            matches = [r for r in eligible if r.period == latest]
            if len(matches) != 1 or len({r.cik for r in eligible}) != 1:
                excluded[symbol] = "AMBIGUOUS_10K_OR_ISSUER"
                continue
            fact = matches[0]
            profitability = fact.income / fact.assets
            change = (fact.income - fact.prior_income) / fact.assets
            if name == "earnings_core":
                floor = min(fact.income, fact.prior_income)
                if floor <= 0:
                    excluded[symbol] = "NEED_TWO_PROFITABLE_YEARS"
                    continue
                if fact.cik in issuers:
                    excluded[symbol] = "DUPLICATE_ISSUER"
                    continue
                issuers.add(fact.cik)
                item["lower_annual_income_usd"] = floor
                factors.extend((profitability, floor))
            else:
                factors.extend((profitability, change))
            item.update(
                income_to_assets=profitability,
                income_change_to_assets=change,
                cik=fact.cik,
                accession=fact.accession,
                fiscal_end=fact.period.isoformat(),
                known_at=fact.known_at.isoformat(),
                source=fact.source,
            )
        rows.append(item)
        features.append(factors)
    if rows:
        ranks = rank_units(np.asarray(features))
        units = np.ones(ranks.shape[1], dtype=np.int64)
        if name == "earnings_core":
            units[-1] = 2
        scores = (ranks @ units) / (len(rows) * units.sum())
        for row, score in zip(rows, scores, strict=True):
            row["score"] = float(score)
        rows.sort(key=lambda item: (-item["score"], item["symbol"]))
    n = min(config.max_positions, (len(rows) + 1) // 2) if len(rows) >= 2 else 0
    ranking = [row["symbol"] for row in rows]
    chosen = ranking[:n]
    buffer = None
    if buffered:
        prior = set(prior_target)
        chosen = retained(ranking, prior, n)
        buffer = {
            "prior_target": sorted(prior),
            "rank_limit": min(len(rows), n + (n + 1) // 2),
            "retained": [s for s in chosen if s in prior],
            "unbuffered": ranking[:n],
            "basis": "PREVIOUS_TARGET_NOT_FILLS",
        }
    targets = {symbol: 1.0 / n for symbol in chosen}
    weights, _ = constrain_weights(targets, config)
    return Selection(
        TargetAllocation(
            decision_at=at,
            weights=weights,
            evidence_ids=[r["accession"] for r in rows if "accession" in r],
        ),
        rows,
        excluded,
        buffer,
    )
