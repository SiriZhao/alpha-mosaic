"""Bounded cross-sectional tilt on a diversified long-only core."""

from collections.abc import Mapping, Sequence

import numpy as np

from alphamosaic.backtesting.models import ReplayConfig
from alphamosaic.portfolio.construction import constrain_weights


def diversified_weights(
    closes: Mapping[str, Sequence[float]], config: ReplayConfig
) -> dict[str, float]:
    """Use only signal-time observations. Never add an implicit benchmark position."""
    if not closes:
        return {}
    symbols = sorted(closes)
    size = min(len(symbols), config.max_positions)
    length = config.lookback + 1
    if any(
        not np.isfinite(values[-length:]).all() or min(values[-length:]) <= 0
        for values in closes.values()
        if len(values)
    ):
        raise ValueError("positive finite closes required")
    # Always hold the diversified core while warming up. If there is no room
    # for every asset, wait for scores instead of picking alphabetical winners.
    if any(len(values) < length for values in closes.values()):
        if size < len(symbols) or any(not len(values) for values in closes.values()):
            return {}
        return constrain_weights({s: 1 / size for s in symbols}, config)[0]
    prices = np.asarray([closes[s][-length:] for s in symbols], dtype=float)
    with np.errstate(over="raise", invalid="raise"):
        try:
            return _rank_tilt(prices, symbols, size, config)
        except FloatingPointError as exc:
            raise ValueError("non-finite tilt features") from exc


def _rank_tilt(
    prices: np.ndarray, symbols: list[str], size: int, config: ReplayConfig
) -> dict[str, float]:
    changes = prices[:, 1:] / prices[:, :-1] - 1
    # A week of reversal is distinct from the earlier trend. Downside
    # deviation counts every session and uses a zero hurdle.
    features = np.column_stack(
        (
            prices[:, -6] / prices[:, 0] - 1,
            1 - prices[:, -1] / prices[:, -6],
            -np.sqrt(np.mean(np.minimum(changes, 0) ** 2, axis=1)),
        )
    )
    if not np.isfinite(features).all():
        raise ValueError("non-finite tilt features")

    # Signed midranks handle exact ties symmetrically, with no scale fitting.
    def score(i: int) -> float:
        return float(np.sign(features[i] - features).mean())

    scores = {symbol: score(i) for i, symbol in enumerate(symbols)}
    chosen = sorted(symbols, key=lambda s: (-scores[s], s))[:size]
    # Half core, half rank-weighted sleeve. Bound each target by 1.5/N
    # before any stricter user limits. Trimmed capital stays in cash.
    raw = {s: 1 + 0.5 * scores[s] for s in chosen}
    total = sum(raw.values())
    return constrain_weights({s: value / total for s, value in raw.items()}, config)[0]


def multi_factor_weights(
    closes: Mapping[str, Sequence[float]], config: ReplayConfig, ablate: str | None = None
) -> dict[str, float]:
    """Original positive-momentum baseline, shared by replay and return-panel studies."""
    rows: dict[str, dict[str, float]] = {}
    for symbol, values in closes.items():
        if len(values) < max(60, config.lookback + 1):
            continue
        prices = np.asarray(values)
        window = prices[-config.lookback - 1 :]
        momentum = float(window[-1] / window[0] - 1)
        if momentum > 0:
            trend = float(np.mean(prices[-20:]) / np.mean(prices[-60:]) - 1)
            volatility = float(np.std(window[1:] / window[:-1] - 1, ddof=1))
            rows[symbol] = {"momentum": momentum, "trend": trend, "volatility": -volatility}
    scores: dict[str, float] = {}
    names = [name for name in ("momentum", "trend", "volatility") if name != ablate]
    for symbol, row in rows.items():
        ranks = []
        for name in names:
            column = [item[name] for item in rows.values()]
            below = sum(value < row[name] for value in column)
            tied = sum(value == row[name] for value in column)
            ranks.append(below + (tied + 1) / 2)
        scores[symbol] = sum(ranks) / len(ranks)
    selected = sorted(scores, key=lambda s: (-scores[s], s))[: config.max_positions]
    total = sum(scores[s] for s in selected)
    return constrain_weights({s: scores[s] / total for s in selected}, config)[0]
