"""Position sizing on the decision close. No knowledge of the next fill."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from alphamosaic.backtesting.models import ReplayConfig
from alphamosaic.backtesting.selection import rank_units, retained
from alphamosaic.backtesting.tilts import diversified_weights, multi_factor_weights
from alphamosaic.enhanced.archive import Panel
from alphamosaic.enhanced.reference import CONTROLS, REGISTRY, SPEC
from alphamosaic.enhanced.signals import issuer_frame, scores


def _project(x: np.ndarray, total: float, cap: float) -> np.ndarray:
    # Projection onto the capped simplex with a scalar water level.
    if total < 0 or total > cap * len(x) + 1e-12:
        raise ValueError("Infeasible simplex")
    # For each interval between knots, the sum of clamped weights is affine.
    knots = np.concatenate((x - cap, x))
    indices = np.argsort(knots, kind="stable")
    level = knots[indices]
    slope = np.cumsum(np.where(indices < len(x), 1, -1))[:-1]
    removed = np.cumsum(np.diff(level) * slope)
    required = cap * len(x) - total
    if required <= 0:
        return np.full(len(x), cap)
    if total == 0:
        return np.zeros_like(x)
    k = min(len(slope) - 1, int(np.searchsorted(removed, required)))
    theta = level[k] + (required - (removed[k - 1] if k else 0)) / max(1, slope[k])
    return np.clip(x - theta, 0, cap)


def risk_mix(
    changes: np.ndarray, market: np.ndarray, prev: np.ndarray, budget: float, rule: str
) -> np.ndarray:
    # Minimise variance of active returns, not variance of total market exposure.
    n = changes.shape[1]
    if rule == "inverse_vol":
        inv = 1 / np.maximum(changes.std(axis=0, ddof=1), 1e-6)
        return _project(budget * inv / inv.sum(), budget, 0.05)
    residual = changes - market[:, None]
    covariance = np.atleast_2d(np.cov(residual, rowvar=False)) * 252
    if rule != "risk_sample":
        covariance = 0.5 * (covariance + np.diag(np.diag(covariance)))
    penalty = 0.1 if rule == "shrink_turnover" else 0.0
    covariance += np.eye(n) * (penalty + 1e-9)
    # Accelerated projected gradient with Lipschitz step. Cap aggregate active dollars.
    step = 1 / np.linalg.eigvalsh(covariance)[-1]
    w = np.full(n, budget / n)
    x = w.copy()
    for k in range(1, 101):
        y = _project(x - step * (covariance @ x - penalty * prev), budget, 0.05)
        if np.max(abs(y - w)) < 1e-9:
            return y
        x = y + (k - 1) / (k + 2) * (y - w)
        w = y
    return w


def controls(
    panel: Panel, i: int, frame: pd.DataFrame, name: str, previous: set[str]
) -> dict[str, float]:
    if name == "SPY_BUY":
        return {"SPY": 1.0}
    if name in ("diversified_tilt", "multi_factor"):
        history = {s: panel.prices[i - 125 : i + 1, j].tolist() for s, j in frame.position.items()}
        return (multi_factor_weights if name == "multi_factor" else diversified_weights)(
            history, ReplayConfig()
        )
    if name == "equal_pool":
        selected = list(frame.index)
    elif name == "equal_covered":
        selected = list(frame.dropna(subset=["cik"]).index)
    elif name == "equal_issuer":
        selected = list(issuer_frame(frame).index)
    else:
        if name.startswith("filing_strength"):
            rows = frame.dropna(subset=["cik"])
            fields = ["trend", "roa", "change"]
        elif name.startswith("earnings_core"):
            rows = frame.loc[frame.floor > 0].sort_index().drop_duplicates("cik")
            fields = ["trend", "roa", "floor", "floor"]
        elif name in ("momentum", "price_strength"):
            rows = frame
            fields = ["trend"]
        else:
            raise ValueError("Unknown archive control")
        if len(rows) < 2:
            raise ValueError("Insufficient eligible history")
        units = rank_units(rows[fields].to_numpy(float)).sum(axis=1)
        order = list(rows.index[np.lexsort((rows.index.to_numpy(), -units))])
        count = min(30 if name == "momentum" else 10, (len(order) + 1) // 2)
        selected = retained(order, previous, count) if name.endswith("_buffer") else order[:count]
    if not selected:
        raise ValueError("Empty control universe")
    return {s: 1 / len(selected) for s in selected}


def choose(values: pd.Series, prior: set[str], rule: str) -> list[str]:
    order = [str(s) for s in values.sort_index().sort_values(ascending=False, kind="stable").index]
    count = min(30, len(order))
    if rule in ("no_buffer", "risk_no_buffer"):
        return order[:count]
    if rule == "band_cost":
        eligible = [s for s in order[:60] if s in prior][:count]
        for s in order:
            if s in eligible:
                continue
            if len(eligible) < count:
                eligible.append(s)
                continue
            worst = min(eligible, key=lambda t: values[t])
            if values[s] - values[worst] < 0.02:
                break
            eligible[eligible.index(worst)] = s
        return eligible
    keep = [s for s in order[:45] if s in prior]
    return (keep + [s for s in order if s not in keep])[:count]


@dataclass
class Allocator:
    name: str
    exclude: frozenset[str] = frozenset()
    coefficients: dict[int, np.ndarray | None] = field(default_factory=dict)
    previous: set[str] = field(default_factory=set)
    vintages: list[dict[str, float]] = field(default_factory=list)
    turn: int = 0

    def __post_init__(self) -> None:
        if self.name not in REGISTRY or self.name == "SPY":
            raise ValueError("Registered investable rule required")

    @property
    def interval(self) -> int:
        return 7 if self.name in SPEC["mechanisms"]["stagger"] else 21

    def decide(
        self, panel: Panel, i: int, raw: pd.DataFrame, held: dict[str, float]
    ) -> dict[str, float]:
        if self.name in CONTROLS:
            frame = raw.loc[~raw.index.isin(self.exclude)]
            targets = controls(panel, i, frame, self.name, self.previous)
            self.previous = set(targets)
            return targets
        frame = issuer_frame(raw, self.exclude)
        if frame.empty:
            raise ValueError("No eligible issuers; check 10-K and price coverage")
        rule = {
            "three_sleeves": "core_quality",
            "three_quality": "stable_residual",
            "three_growth": "consistent_growth",
            "three_risk": "shrink_turnover",
        }.get(self.name, self.name)
        year = panel.date_at(i).year
        if rule == "ridge" and year >= 2019 and year not in self.coefficients:
            raise ValueError("Missing time-split model")
        values = scores(frame, rule, self.coefficients.get(year))
        if values.empty or not np.isfinite(values).all():
            raise ValueError("Required signal unavailable")
        prior = set(held)
        if self.vintages:
            prior = set(self.vintages[self.turn]) & set(held)
        selected = choose(values, prior, rule)
        active = {"active20": 0.2, "active70": 0.7, "pure_active": 1.0}.get(rule, 0.4)
        if rule in SPEC["mechanisms"]["quality"] and rule != "ridge":
            active = 0.7
        if rule == "breadth" and (frame.trend > 0).mean() < 0.5:
            active = 0.2
        weights = np.full(len(selected), active / 30)
        if rule in SPEC["mechanisms"]["construction"] and rule != "band_cost":
            px = panel.prices[i - 63 : i + 1][:, frame.loc[selected, "position"].to_numpy(int)]
            spy = panel.spy[i - 63 : i + 1]
            weights = risk_mix(
                px[1:] / px[:-1] - 1,
                spy[1:] / spy[:-1] - 1,
                np.array([held.get(s, 0.0) for s in selected]),
                float(weights.sum()),
                rule,
            )
        targets = {s: float(w) for s, w in zip(selected, weights, strict=True) if w > 1e-12}
        if active < 1:
            targets["SPY"] = 1 - active
        if self.interval == 7:
            if not self.vintages:
                self.vintages = [targets.copy() for _ in range(3)]
            else:
                self.vintages[self.turn] = targets
            self.turn = (self.turn + 1) % 3
            combined: dict[str, float] = {}
            for sleeve in self.vintages:
                for name, w in list(sleeve.items()):
                    if name != "SPY" and name not in frame.index:
                        del sleeve[name]
                        continue
                    combined[name] = combined.get(name, 0.0) + w / 3
            targets = combined
        if sum(targets.values()) > 1 + 1e-10 or any(
            w < 0 or (s != "SPY" and w > 0.05000001) for s, w in targets.items()
        ):
            raise ValueError("Infeasible active budget")
        return targets
