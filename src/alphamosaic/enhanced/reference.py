"""Pinned, local, research-only total-return index and post-hoc attribution inputs."""

from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

PROTOCOL = Path(__file__).with_name("protocol.json")
SPEC = json.loads(PROTOCOL.read_bytes())
PROTOCOL_ID = hashlib.sha256(PROTOCOL.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
HOLDOUT_FILE = PROTOCOL.with_name("holdout.json")
HOLDOUT_ID = hashlib.sha256(HOLDOUT_FILE.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
HOLDOUT: dict[str, Any] = json.loads(HOLDOUT_FILE.read_bytes())
if (
    HOLDOUT_ID != "d07be92c58e3159c79c0d98d32eae9fb00453e3cb50dd4b8804ac6a5a6784ada"
    or HOLDOUT.get("parent_sha256_lf") != PROTOCOL_ID
    or HOLDOUT.get("candidate") != SPEC["primary"]
):
    raise ValueError("Unrecognized protocol or prospective calendar. Restore the verified package.")
CANDIDATES: tuple[str, ...] = tuple(
    case for family in SPEC["mechanisms"].values() for case in family
)
CONTROLS: tuple[str, ...] = tuple(SPEC["controls"])
REGISTRY = {
    name: {
        "name": name,
        "family": family,
        "dataset": "sp500_archive",
        "requires": "verified historical constituents, SEC annuals and adjusted close",
        "execution": "NEXT_CLOSE_RECONSTRUCTED",
        "default": False,
    }
    for family, names in {**SPEC["mechanisms"], "control": CONTROLS}.items()
    for name in names
}


def _verified(folder: Path, filename: str) -> bytes:
    path = folder / filename
    if not path.resolve().is_relative_to(folder.resolve()) or not path.is_file():
        raise ValueError(f"Missing pinned supplement/{filename}. See the local archive guide.")
    if path.stat().st_size > 2_000_000:
        raise ValueError("Oversized reference file")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != SPEC["supplement_sha256"][filename]:
        raise ValueError(f"Revised or damaged supplement/{filename}. Restore the verified version.")
    return data


def total_return(folder: Path, dates: pd.DatetimeIndex) -> np.ndarray:
    payload = json.loads(_verified(folder, "sptr.json"))["chart"]
    if payload["error"] or len(payload["result"]) != 1:
        raise ValueError("Invalid index response")
    item = payload["result"][0]
    meta = item["meta"]
    if [
        meta.get(k)
        for k in ("symbol", "currency", "instrumentType", "exchangeTimezoneName", "longName")
    ] != ["^SP500TR", "USD", "INDEX", "America/New_York", "S&P 500 (TR)"]:
        raise ValueError("Wrong benchmark identity, currency or clock")
    stamps = pd.DatetimeIndex(pd.to_datetime(item["timestamp"], unit="s", utc=True))
    days = pd.DatetimeIndex(stamps.tz_convert("America/New_York").strftime("%Y-%m-%d"))
    prices = np.asarray(item["indicators"]["quote"][0]["close"], dtype=float)
    if (
        len(prices) != len(days)
        or not days.is_unique
        or not days.is_monotonic_increasing
        or not (np.isfinite(prices) & (prices > 0)).all()
    ):
        raise ValueError("Incomplete index marks")
    keep = (days >= dates[0]) & (days <= dates[-1])
    if not days[keep].equals(dates):
        raise ValueError("SPTR and XNYS sessions differ. No forward filling.")
    return prices[keep]


def factors(folder: Path, dates: pd.DatetimeIndex) -> pd.DataFrame:
    frames = []
    for name, fields in (
        ("ff5.zip", ["market", "smb", "hml", "rmw", "cma", "rf"]),
        ("mom.zip", ["momentum"]),
    ):
        with zipfile.ZipFile(io.BytesIO(_verified(folder, name))) as z:
            rows = z.read(z.namelist()[0]).splitlines()
        data = [line.decode("ascii").split(",") for line in rows if re.match(rb"^\d{8},", line)]
        table = pd.DataFrame(data, columns=pd.Index(["date", *fields]))
        table.index = pd.to_datetime(table.pop("date"), format="%Y%m%d")
        frame = table.loc[dates, fields].astype(float)
        if (
            not frame.index.equals(dates)
            or not np.isfinite(frame.values).all()
            or (frame <= -99).any().any()
        ):
            raise ValueError("Incomplete or duplicate academic factor data")
        frames.append(frame / 100)
    return pd.concat(frames, axis=1)


def regression(returns: np.ndarray, ff: pd.DataFrame, lags: int = 21) -> dict[str, Any]:
    """OLS excess return with Newey-West/Bartlett covariance. Diagnostic, never a feature."""
    y = returns - ff.rf.to_numpy(float)
    out = {}
    for columns in (["market"], ["market", "smb", "hml", "rmw", "cma", "momentum"]):
        x = np.column_stack((np.ones(len(y)), ff[columns].to_numpy(float)))
        if len(x) <= lags or np.linalg.matrix_rank(x) != x.shape[1]:
            raise ValueError("Insufficient factor history")
        bread = np.linalg.inv(x.T @ x)
        coef = bread @ x.T @ y
        errors = y - x @ coef
        scores = errors[:, None] * x
        meat = scores.T @ scores
        for lag in range(1, lags + 1):
            product = scores[lag:].T @ scores[:-lag]
            meat += (1 - lag / (lags + 1)) * (product + product.T)
        se = np.sqrt(np.maximum(np.diag(bread @ meat @ bread), 0))
        out["CAPM" if len(columns) == 1 else "FF5_MOM"] = {
            "observations": len(y),
            "hac_lags": lags,
            "coefficients": {
                name: {
                    "estimate": float(b),
                    "se": float(s),
                    "ci95": [float(b - 1.96 * s), float(b + 1.96 * s)],
                }
                for name, b, s in zip(["daily_intercept", *columns], coef, se, strict=True)
            },
            "annualized_intercept_linear": float(coef[0] * 252),
            "attribution_only": True,
        }
    return out
