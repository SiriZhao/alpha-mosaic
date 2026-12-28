"""Decision-time features, distinct from the ex-post outcome diagnostics."""

from __future__ import annotations

import hashlib
import os
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from uuid import uuid4

import numpy as np
import pandas as pd

from alphamosaic.backtesting.selection import rank_units
from alphamosaic.enhanced.archive import Panel
from alphamosaic.enhanced.reference import PROTOCOL_ID

FIELDS = [
    "roa",
    "change",
    "trend",
    "defensive",
    "stability",
    "residual_vol",
    "residual_trend",
    "floor",
]
BASE = FIELDS[:4]


def signal_frame(panel: Panel, i: int) -> pd.DataFrame:
    """One row per class, unique issuer flag chosen before cross-sectional ranking."""
    if i < 125 or i >= len(panel.days):
        raise ValueError("Need 126 closes through decision date")
    history = slice(i - 125, i + 1)
    active = (panel.member[history] & panel.tradable[history]).all(axis=0)
    mask = np.flatnonzero(active)
    p = panel.prices[history][:, mask]
    if not len(mask) or not np.isfinite(p).all() or (p <= 0).any():
        raise ValueError("Invalid decision history")
    tickers = [panel.symbols[n] for n in mask]
    returns = p[-63:] / p[-64:-1] - 1
    spy = panel.spy[history]
    market = spy[-63:] / spy[-64:-1] - 1
    spread = market - market.mean()
    if spread @ spread <= 0:
        raise ValueError("SPY variance unavailable")
    beta = (spread @ returns) / (spread @ spread)
    momentum = p[-22] / p[0] - 1
    frame = pd.DataFrame(
        {
            "position": mask,
            "trend": momentum,
            "defensive": -np.std(returns, axis=0, ddof=1),
            "residual_vol": -np.std(returns - market[:, None] * beta, axis=0, ddof=1),
            "residual_trend": momentum - beta * (spy[-22] / spy[0] - 1),
            "beta": beta,
            "dollar_volume": np.median(panel.dollar_volume[i - 59 : i + 1][:, mask], axis=0),
        },
        index=pd.Index(tickers, name="symbol"),
    )
    eligible = panel.eligible(i)
    sectors = panel.sectors(i)
    facts = []
    for symbol in tickers:
        if (filing := eligible.get(symbol)) is None:
            continue
        scale = filing.assets
        change = (filing.income - filing.prior_income) / scale
        facts.append(
            dict(
                symbol=symbol,
                cik=filing.cik,
                accession=filing.accession,
                known_at=filing.known_at.isoformat(),
                assets=scale,
                sector=sectors.get(symbol),
                roa=filing.income / scale,
                change=change,
                stability=-abs(change),
                floor=min(filing.income, filing.prior_income),
            )
        )
    if not facts:
        raise ValueError("NO_ELIGIBLE_10K: restore verified SEC and dated CIK inputs")
    frame = frame.join(pd.DataFrame(facts).set_index("symbol"))
    frame["chosen"] = False
    frame["class_rule"] = "NO_FILING"
    for _, names in frame.groupby("cik").groups.items():
        if len(names) == 1:
            continue
        dv = frame.loc[names, "dollar_volume"]
        complete = bool((np.isfinite(dv) & (dv > 0)).all())
        chosen = min(names, key=lambda s: (-dv.loc[s] if complete else 0, s))
        frame.loc[names, "class_rule"] = "MEDIAN_60" if complete else "ID_FALLBACK"
        frame.loc[chosen, "chosen"] = True
    singles = frame.cik.notna() & ~frame.cik.duplicated(keep=False)
    frame.loc[singles, "chosen"] = True
    frame.loc[singles, "class_rule"] = "UNIQUE"
    conflicts = frame.index.isin(panel.identity_conflicts(i))
    frame.loc[conflicts, "chosen"] = False
    frame.loc[conflicts, "class_rule"] = "AMBIGUOUS_126D_CIK"
    return frame


def _hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def feature_book(
    panel: Panel, days: list[int], cache: Path | None, progress: Callable[[str], None]
) -> dict[int, pd.DataFrame]:
    """Parquet only. Reject a damaged cache, no untrusted pickle deserialization."""
    key = hashlib.sha256(
        str(
            (
                panel.digest,
                PROTOCOL_ID,
                _hash(Path(__file__)),
                _hash(Path(__file__).with_name("archive.py")),
                days,
            )
        ).encode()
    ).hexdigest()
    target = cache / f"signals-{key}.parquet" if cache else None
    if target is not None:
        checksum = target.with_suffix(".sha256")
        if target.is_symlink() or checksum.is_symlink():
            raise ValueError("Signal cache links are not supported")
        if target.exists() or checksum.exists():
            if (
                target.is_file()
                and checksum.is_file()
                and checksum.stat().st_size == 64
                and _hash(target).encode("ascii") == checksum.read_bytes()
            ):
                progress("Reading verified dated signals")
                frame = pd.read_parquet(target)
                result = {
                    int(str(i)): group.drop(columns="session")
                    for i, group in frame.groupby("session")
                }
                if sorted(result) == days:
                    return result
            # Retain the original bytes for investigation. Never repair source archives.
            progress("Feature cache failed integrity. Rebuilding from verified inputs.")
            for entry in (target, checksum):
                if entry.is_file():
                    entry.rename(entry.with_suffix(f".{uuid4().hex}.damaged"))
                elif entry.exists():
                    raise ValueError("Unexpected directory in feature cache")
    book = {}
    for k, i in enumerate(days):
        if not k % 12:
            progress(f"Signals {k}/{len(days)}")
        book[i] = signal_frame(panel, i)
    if target is not None:
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_suffix(f".{uuid4().hex}.tmp")
        pd.concat([v.assign(session=k) for k, v in book.items()]).to_parquet(temp)
        checksum = temp.with_suffix(".sha256")
        checksum.write_text(_hash(temp), "ascii")
        os.replace(temp, target)
        os.replace(checksum, target.with_suffix(".sha256"))
    return book


def issuer_frame(frame: pd.DataFrame, exclude: frozenset[str] = frozenset()) -> pd.DataFrame:
    return frame.loc[frame.chosen & ~frame.index.isin(exclude)]


def scores(frame: pd.DataFrame, rule: str, ridge: np.ndarray | None = None) -> pd.Series:
    fields = {
        "no_lowvol": BASE[:3],
        "no_filing": BASE[2:],
        "core_momentum": ["trend"],
        "profit_trend": BASE[:3],
        "stable_residual": [*BASE[:3], "stability", "residual_vol"],
        "consistent_growth": ["roa", "floor", "change", "trend", "residual_trend"],
        "large_profit": ["roa", "trend", "floor", "floor"],
        "profit_no_size": ["roa", "trend"],
        "residual_trend": ["roa", "change", "residual_trend", "defensive"],
        "quality_only": ["roa", "change", "stability"],
    }.get(rule, BASE)
    if rule == "large_profit":
        frame = frame.loc[frame.floor > 0]
    if rule == "industry_quality":
        frame = frame.loc[frame.groupby("sector").roa.transform("size") >= 5]
        ranks = frame.groupby("sector")[fields].rank(method="average")
        count = frame.groupby("sector").roa.transform("size")
        return ((ranks.mean(axis=1) - 0.5) / count).round(14)
    if frame.empty:
        return pd.Series(dtype=float)
    if rule == "ridge" and ridge is not None:
        return pd.Series(
            rank_units(frame[FIELDS].to_numpy(float)) @ ridge / len(frame), index=frame.index
        )
    values = frame[fields].to_numpy(float)
    if rule == "robust_quality":
        limits = np.quantile(values, [0.02, 0.98], axis=0)
        values = np.clip(values, *limits)
    return pd.Series(
        0.5 + rank_units(values).sum(axis=1) / (2 * len(frame) * len(fields)), index=frame.index
    )


def outcome(panel: Panel, frame: pd.DataFrame, i: int, horizon: int) -> np.ndarray:
    """Diagnostic labels only. Stop at removal, leave the balance in cash. Unpriced -> missing."""
    idx = frame.position.to_numpy(int)
    times = slice(i + 1, i + 2 + horizon)
    member = panel.member[times][:, idx]
    traded = panel.tradable[times][:, idx]
    prices = panel.prices[times][:, idx]
    last = np.where(member.all(axis=0), horizon, np.argmax(~member, axis=0))
    price = prices[last, np.arange(len(idx))]
    missing = (~np.isfinite(prices) & (np.arange(horizon + 1)[:, None] <= last)).any(axis=0)
    ok = member[0] & traded[0] & traded[last, np.arange(len(idx))] & ~missing
    return np.where(ok, price / prices[0] - 1, np.nan)


def diagnostics(panel: Panel, book: dict[int, pd.DataFrame], dates: list[int]) -> pd.DataFrame:
    rows = []
    last: dict[tuple[str, int], set[str]] = defaultdict(set)
    for i in dates:
        frame = issuer_frame(book[i])
        features = {k: frame[k] for k in FIELDS}
        features["core_quality"] = scores(frame, "core_quality")
        for rule in (
            "large_profit",
            "profit_no_size",
            "profit_trend",
            "stable_residual",
            "industry_quality",
        ):
            # Preserve the actual eligible cross-section for each combined score.
            features[rule] = scores(frame, rule)
        for h in [5, 21, 63]:
            if i + 1 + h >= len(panel.days):
                continue
            y = outcome(panel, frame, i, h)
            for name, series in features.items():
                if series.empty:
                    continue
                subset = frame.loc[series.index]
                labels = y[frame.index.get_indexer(series.index)]
                valid = np.isfinite(labels)
                if valid.sum() < 2:
                    continue
                ranks = series.rank(pct=True, method="average")
                group = np.ceil(ranks.to_numpy() * 5).astype(int)
                avg = [
                    float(labels[(group == q) & valid].mean())
                    if ((group == q) & valid).any()
                    else None
                    for q in range(1, 6)
                ]
                top = set(subset.index[group == 5])
                prev = last[name, h]
                corr = rank_units(np.column_stack([series.to_numpy()[valid], labels[valid]]))
                rows.append(
                    {
                        "date": str(panel.date_at(i)),
                        "horizon": h,
                        "feature": name,
                        "covered": len(subset),
                        "labels": int(valid.sum()),
                        "members": int(panel.member[i].sum()),
                        "ic": float(np.corrcoef(corr.T)[0, 1])
                        if np.all(corr.std(axis=0) > 0)
                        else None,
                        "top_replaced": len(prev - top) / len(prev) if prev else None,
                        "spread": avg[-1] - avg[0]
                        if avg[-1] is not None and avg[0] is not None
                        else None,
                        "monotone": bool(np.all(np.diff(np.asarray(avg, float)) >= 0))
                        if None not in avg
                        else None,
                        **{f"q{q + 1}": a for q, a in enumerate(avg)},
                    }
                )
                last[name, h] = top
    return pd.DataFrame(rows)


def train(
    panel: Panel,
    book: dict[int, pd.DataFrame],
    dates: list[int],
    exclude: frozenset[str] = frozenset(),
) -> tuple[dict[int, np.ndarray | None], list[dict]]:
    """Expanding by calendar year. Only labels fully observable before the embargo are read."""
    estimators: dict[int, np.ndarray | None] = {}
    evidence = []
    for year in range(2019, min(2025, panel.date_at(len(panel.days) - 1).year) + 1):
        boundary = int(panel.days.searchsorted(f"{year}-01-01"))
        split = int(panel.days.searchsorted(f"{year - 1}-01-01"))
        fit = [i for i in dates if i + 22 + 5 < split]
        validation = [i for i in dates if split <= i and i + 22 + 5 < boundary]

        def sample(i: int) -> tuple[np.ndarray, np.ndarray]:
            rows = issuer_frame(book[i], exclude)
            y = outcome(panel, rows, i, 21)
            valid = np.isfinite(y)
            if valid.sum() < 200:
                raise ValueError("Insufficient ridge coverage")
            x = rank_units(rows[FIELDS].to_numpy(float)) / len(rows)
            target = rank_units(y[valid, None])[:, 0] / valid.sum()
            return x[valid], target

        if len(fit) < 25 or not validation:
            raise ValueError("Insufficient time folds")
        samples = [sample(i) for i in fit]
        gram = sum(
            (x.T @ x / len(x) for x, _ in samples), start=np.zeros((len(FIELDS), len(FIELDS)))
        )
        xy = sum((x.T @ y / len(x) for x, y in samples), start=np.zeros(len(FIELDS)))
        coef = np.linalg.solve(gram + 0.1 * len(samples) * np.eye(len(FIELDS)), xy)
        ics = []
        for i in validation:
            x, y = sample(i)
            prediction = rank_units((x @ coef)[:, None])[:, 0]
            ics.append(float(np.corrcoef(prediction, y)[0, 1]))
        use = float(np.mean(ics)) > 0
        estimators[year] = coef if use else None
        evidence.append(
            {
                "test_year": year,
                "train_dates": len(fit),
                "validation_dates": len(ics),
                "train_last_label": str(panel.date_at(fit[-1] + 22)),
                "validation_last_label": str(panel.date_at(validation[-1] + 22)),
                "test_dates": sum(panel.date_at(i).year == year for i in dates),
                "coefficient": coef.tolist(),
                "mean_validation_ic": float(np.mean(ics)),
                "rule": "ridge" if use else "core_quality",
                "embargo": 5,
            }
        )
    return estimators, evidence
