"""Post-hoc challengers. Retained for audit only, never eligible for automatic selection."""

import numpy as np

PRICE_TESTS = ("drift", "persistence", "leaders", "risk_scaled")
TRACK_TESTS = ("track", "track_trend", "track_reversal", "track_one_day", "track_defensive")


def _rank(x: np.ndarray) -> np.ndarray:
    return np.sign(x[:, None] - x).mean(axis=1)


def exploratory(name: str, history: np.ndarray) -> np.ndarray:
    """126 levels up to signal close. Tracker column zero is information only."""
    if history.shape[0] != 126:
        raise ValueError("126 historical levels required")
    if name in PRICE_TESTS:
        if name == "drift":
            score = _rank(history[-1] / history[0])
        elif name == "persistence":
            score = np.mean(
                [_rank(history[-1 - k] / history[-64 - k]) for k in range(0, 64, 5)], axis=0
            )
        elif name == "leaders":
            score = np.mean([_rank(history[-1] / history[-1 - k]) for k in (21, 63, 125)], axis=0)
        else:
            log = np.diff(np.log(history), axis=0)
            score = np.mean(
                [
                    _rank(log[-k:].mean(axis=0) / np.maximum(1e-8, log[-k:].std(axis=0)))
                    for k in (21, 63, 125)
                ],
                axis=0,
            )
        return (1 + score) / len(score)
    if name not in TRACK_TESTS:
        raise ValueError("unknown exploratory variant")
    ret = history[1:] / history[:-1] - 1
    active = ret[:, 1:] - ret[:, [0]]
    n = active.shape[1]
    gram = active.T @ active
    penalty = float(np.trace(gram)) / n * 0.03
    # Equality-constrained ridge solution followed by simplex projection.
    w = np.linalg.solve(gram + np.eye(n) * penalty, np.ones(n)) if penalty > 0 else np.ones(n)
    w = w / w.sum()
    if w.min() < 0:
        order = np.sort(w)[::-1]
        w = np.maximum(w - np.max((np.cumsum(order) - 1) / np.arange(1, n + 1)), 0)
    if name != "track":
        tilt = {
            "track_trend": history[-1, 1:] / history[0, 1:],
            "track_reversal": history[-6, 1:] / history[-1, 1:],
            "track_one_day": history[-2, 1:] / history[-1, 1:],
            "track_defensive": -ret[:, 1:].std(axis=0),
        }[name]
        w = w * (1 + 0.5 * _rank(tilt))
        w = w / w.sum()
    return np.concatenate(([0.0], w))
