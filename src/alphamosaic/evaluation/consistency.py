"""Descriptive evidence for paired, consecutive, non-overlapping windows."""

from collections.abc import Sequence
from typing import Any

import numpy as np


def paired_consistency(
    strategy: Sequence[float | None],
    reference: Sequence[float | None],
    window_sessions: int,
    *,
    traded: bool = True,
) -> dict[str, Any]:
    """Do not condition on successful benchmarks or fills. Ties never count as wins."""
    n = len(strategy)
    if len(reference) != n or not n or window_sessions <= 0:
        raise ValueError("paired nonempty equal-length windows required")
    pairs = np.asarray([strategy, reference], dtype=float)
    valid = (np.isfinite(pairs) & (pairs >= -1)).all(axis=0)
    if not valid.all():
        return {"status": "INCOMPLETE_PAIRS", "windows": n, "covered": int(valid.sum())}
    excess = pairs[0] - pairs[1]
    wins = int(np.count_nonzero(excess > 0))
    mean = float(excess.mean())
    interval = None
    # Four adjacent quarters preserve some serial dependence. Never treat
    # overlapping strategies, individual days or repeated runs as extra trials.
    if not traded:
        status = "NO_TRADES"
    elif window_sessions != 63:
        status = "NON_QUARTERLY_DESCRIPTIVE_ONLY"
    elif n < 20:
        status = "INSUFFICIENT_WINDOWS"
    else:
        rng = np.random.default_rng(42)
        starts = rng.integers(0, n, size=(5000, (n + 3) // 4))
        idx = (starts[:, :, None] + np.arange(4)) % n
        means = excess[idx.reshape(5000, -1)[:, :n]].mean(axis=1)
        interval = np.quantile(means, [0.025, 0.975]).tolist()
        with np.errstate(divide="ignore"):
            wealth = np.log1p(pairs).sum(axis=1)
        ahead = wealth[0] > wealth[1]
        meets = wins / n >= 0.75 and mean >= 0.005 and interval[0] > 0 and ahead
        status = "HISTORICAL_SCREEN_ONLY" if meets else "BELOW_TARGET"
    return {
        "status": status,
        "windows": n,
        "window_sessions": window_sessions,
        "wins": wins,
        "ties": int(np.count_nonzero(excess == 0)),
        "win_rate": wins / n,
        "mean_excess": mean,
        "median_excess": float(np.median(excess)),
        "worst_excess": float(excess.min()),
        "mean_excess_block_ci95": interval,
    }
