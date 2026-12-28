"""Check optional analytics on local history and, only on request, OpenBB Nasdaq.

Run this module in a dedicated Python process. Configuration and output are disposable.
No paid service, broker, SEC online endpoint, Yahoo or Market History call is made.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
from datetime import UTC, date, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any
from uuid import uuid4

import numpy as np
import pandas as pd

from alphamosaic.core.contracts import ProviderEvidence, Status
from alphamosaic.core.service import ApplicationService
from alphamosaic.enhanced.archive import Panel, read_panel
from alphamosaic.evaluation.quantstats_adapter import QuantStatsAdapter
from alphamosaic.integrations.registry import IntegrationRegistry
from alphamosaic.providers.openbb import OpenBBDataProvider
from alphamosaic.providers.sec_edgar import SecEdgarAdapter

START = date(2025, 1, 2)
END = date(2025, 12, 31)
UNIVERSE = ("AAPL", "MSFT", "JPM")


def _version(package: str) -> str | None:
    try:
        return version(package)
    except PackageNotFoundError:
        return None


def _isolate(output: Path) -> None:
    for key, folder in {
        "HOME": "user",
        "USERPROFILE": "user",
        "APPDATA": "appdata",
        "LOCALAPPDATA": "local",
        "MPLCONFIGDIR": "matplotlib",
        "ALPHAMOSAIC_HOME": "home",
        "XDG_CONFIG_HOME": "config",
        "XDG_CACHE_HOME": "cache",
    }.items():
        path = output / "isolated" / folder
        path.mkdir(parents=True, exist_ok=True)
        os.environ[key] = str(path)
    # No third-party secret is needed. Keep SEC health configuration local to its adapter.
    for key in list(os.environ):
        if key.startswith(("DANELFIN_", "OPENBB_", "ALPACA_", "APCA_", "TRADINGAGENTS_")):
            del os.environ[key]
    os.environ["OPENBB_AUTO_BUILD"] = "false"


def _evidence(record: ProviderEvidence) -> dict:
    # Do not persist raw upstream exceptions, HTML, request headers or provider payloads.
    labels = (
        "429",
        "403",
        "502",
        "503",
        "504",
        "certificate",
        "timeout",
        "dns",
        "tls",
        "rate_limit",
        "upstream_failure",
        "no_history",
        "no_results",
        "blocked",
        "connection",
        "quota",
        "unreachable",
        "no data",
        "no results",
        "empty",
        "validation",
        "period_alignment",
        "missing_volume",
        "insufficient_history",
        "truncated_history",
        "incomplete_fundamentals",
        "post_history_period",
        "publication_time_unverified",
        "missing_fiscal_period",
        "stale",
        "mismatch",
        "currency",
        "worker",
        "network",
        "resolve",
        "denied",
    )
    raw = " ".join(record.diagnostics).lower()
    diagnostics = sorted({tag for tag in labels if tag in raw})
    types = re.findall(
        r"\b(?:ValueError|ValidationError|KeyError|TypeError)\b", " ".join(record.diagnostics)
    )
    return {
        "source": record.source,
        "source_url": str(record.source_url),
        "endpoint": record.endpoint,
        "symbol": record.symbol,
        "status": record.status.value,
        "rows_received": record.row_count,
        "requested_at": record.requested_at.isoformat(),
        "completed_at": record.completed_at.isoformat(),
        "known_at": record.known_at.isoformat(),
        "license_scope": record.license_scope,
        "adjustment": record.adjustment_policy,
        "data_quality": record.data_quality.value,
        "diagnostic_count": len(record.diagnostics),
        "signals": diagnostics,
        "errors": sorted(set(types)),
    }


def _openbb(runtime: Path, live: bool) -> dict:
    adapter = OpenBBDataProvider(runtime=runtime, timeout=40, fundamentals=True)
    before = adapter.health()
    result: dict[str, Any] = {
        "installation": before.status.value,
        "live_requested": live,
        "history": [],
        "screener": {"status": "NOT_RUN"},
        "research_ready": False,
        "index": "NOT_RUN_NO_PUBLIC_PROVIDER_METHOD",
    }
    if not live or before.status not in {Status.OK, Status.PARTIAL}:
        return {**result, "status": "NOT_RUN"}
    complete = True
    for symbol in ("AAPL", "SPY"):
        print(f"OpenBB Nasdaq {symbol} history {START}..{END}", flush=True)
        batch = adapter.history(symbol, START, END)
        health = adapter.health()
        evidence = batch.evidence[0]
        profile = batch.identity
        filing = batch.fundamentals
        known = all(
            row.known_at <= evidence.completed_at
            and row.symbol == symbol
            and START <= row.session <= END
            for row in batch.bars
        )
        if batch.bars and not known:
            raise ValueError("OpenBB returned a bar with an invalid symbol or timestamp")
        result["history"].append(
            {
                **_evidence(evidence),
                "bars": len(batch.bars),
                "connected": health.connected,
                "validated": health.data_validated,
                "exchange": profile.exchange if profile else None,
                "verified": profile.identity_verified if profile else None,
                "currency": profile.currency if profile else None,
                "withheld_fiscal_period": evidence.provenance.get("withheld_fiscal_period"),
                "first": str(batch.bars[0].session) if batch.bars else None,
                "last": str(batch.bars[-1].session) if batch.bars else None,
                "fundamentals": {
                    "period": str(filing.fiscal_period) if filing.fiscal_period else None,
                    "known_at": filing.known_at.isoformat(),
                    "fields": [
                        name
                        for name in ("revenue", "net_income", "return_on_equity")
                        if getattr(filing, name) is not None
                    ],
                }
                if filing
                else None,
            }
        )
        if batch.status != Status.OK or not health.data_validated or evidence.diagnostics:
            complete = False
        # A quota/transport issue may affect all Nasdaq endpoints. No auto-retry.
        for blocked in (Status.QUOTA, Status.TIMEOUT, Status.NETWORK_ERROR, Status.UNAVAILABLE):
            if batch.status == blocked or any(blocked.value in msg for msg in evidence.diagnostics):
                return {**result, "status": blocked.value}
    print("OpenBB Nasdaq current screener", flush=True)
    names, _ = adapter.universe(3)
    evidence = adapter.last_universe_evidence[0]
    result["screener"] = {
        **_evidence(evidence),
        "verified_sample": sum(row.identity_verified for row in names),
        "coverage": "CURRENT_SURVIVORSHIP_BIASED",
    }
    result["status"] = (
        evidence.status.value
        if evidence.status != Status.OK or (complete and len(names) == 3)
        else "PARTIAL"
    )
    return result


def _reference(returns: np.ndarray) -> dict:
    if not np.isfinite(returns).all() or len(returns) < 2 or np.min(returns) <= -1:
        raise ValueError("a continuous positive price sample is required")
    nav = np.r_[1.0, np.cumprod(1 + returns)]
    vol = np.std(returns, ddof=1)
    downside = np.sqrt(np.mean(np.minimum(returns, 0.0) ** 2))
    return {
        "return": float(nav[-1] - 1),
        "cagr": float(nav[-1] ** (252 / len(returns)) - 1),
        "max_drawdown": float(np.min(nav / np.maximum.accumulate(nav) - 1)),
        "volatility": float(vol * np.sqrt(252)),
        "sharpe": float(np.mean(returns) * np.sqrt(252) / vol) if vol else None,
        "sortino": float(np.mean(returns) * np.sqrt(252) / downside) if downside else None,
    }


def _quantstats(prices: pd.DataFrame) -> dict:
    if not _version("quantstats"):
        return {"status": "NOT_INSTALLED"}
    returns = prices.pct_change(fill_method=None).iloc[1:]
    results = {}
    passed = True
    for symbol in prices.columns:
        metrics = QuantStatsAdapter().metrics(returns[symbol])
        reference = _reference(returns[symbol].to_numpy())
        checks = {}
        for key, expected in reference.items():
            observed = metrics[key]
            checks[key] = (
                observed is None and expected is None
                if observed is None or expected is None
                else math.isclose(observed, expected, rel_tol=0, abs_tol=1e-10)
            )
        passed &= all(checks.values())
        results[symbol] = {"metrics": metrics, "reference": reference, "passed": checks}
    return {
        "status": "PASSED" if passed else "MISMATCH",
        "symbols": results,
        "observations": len(returns),
        "periods_per_year": 252,
        "rf": 0,
    }


def _portfolio(
    service: ApplicationService, prices: pd.DataFrame, digest: str, quality: str
) -> dict:
    result = service.optimize_portfolio(
        {s: prices[s].tolist() for s in prices},
        [date.fromisoformat(str(day)[:10]) for day in prices.index],
        lower_bound=0,
        upper_bound=0.6,
        data_quality=quality,
        source_references={s: digest for s in prices},
    )
    if result.get("status") != "COMPUTED":
        return {"status": result.get("status")}
    assets = list(prices.columns)
    weights = np.asarray([result["weights"][symbol] for symbol in assets])
    returns = prices.pct_change(fill_method=None).iloc[1:].to_numpy()
    covariance = np.cov(returns, rowvar=False, ddof=1) * 252
    observed = np.array([[result["covariance"][s][t] for t in assets] for s in assets])
    vol = float(np.sqrt(weights @ covariance @ weights))
    reference = np.repeat(1 / len(assets), len(assets))
    budget = float(weights.sum())
    checks = {
        "covariance": bool(np.allclose(observed, covariance, rtol=0, atol=1e-10)),
        "budget": abs(budget - 1) < 1e-8,
        "bounds": bool((weights >= -1e-9).all() and (weights <= 0.6 + 1e-9).all()),
        "risk": abs(result["portfolio_performance"]["volatility"] - vol) < 1e-8,
        "variance_not_above_equal": bool(vol**2 <= reference @ covariance @ reference + 1e-10),
    }
    return {
        "status": "PASSED" if all(checks.values()) else "MISMATCH",
        "weights": result["weights"],
        "checks": checks,
        "annual_volatility": vol,
        "observations": len(returns),
    }


def _archive(service: ApplicationService, panel: Panel) -> dict:
    dates = panel.days
    first = int(dates.searchsorted(START.isoformat()))
    last = int(dates.searchsorted(END.isoformat()))
    ids = [panel.symbols.index(s) for s in UNIVERSE]
    if (
        panel.date_at(first) != START
        or panel.date_at(last) != END
        or not panel.tradable[first : last + 1, ids].all()
    ):
        raise ValueError("incomplete history for the fixed acceptance universe")
    prices = pd.DataFrame(
        panel.prices[first : last + 1, ids],
        index=dates[first : last + 1],
        columns=pd.Index(list(UNIVERSE)),
    )
    if not np.isfinite(prices.to_numpy()).all() or prices.min().min() <= 0:
        raise ValueError("invalid historical observations")
    filings = panel.eligible(last)
    facts = {}
    for name in UNIVERSE:
        filing = filings[name]
        facts[name] = {
            "accession": filing.accession,
            "period": str(filing.period),
            "filed": str(filing.filed),
            "known_at": filing.known_at.isoformat(),
            "retrieved_at": filing.retrieved_at.isoformat(),
            "source": filing.source,
            "cik": filing.cik,
        }
    print("Checking QuantStats and PyPortfolioOpt", flush=True)
    return {
        "status": "HISTORICAL_RECONSTRUCTED",
        "digest": panel.digest,
        "sessions": len(prices),
        "symbols": list(UNIVERSE),
        "start": str(START),
        "end": str(END),
        "filings": facts,
        "manifest_files": panel.metadata["archive_files"],
        "annual_filings": panel.metadata["annual_filings"],
        "issuers": panel.metadata["issuers"],
        "adjustment": panel.metadata["valuation"],
        "pit": panel.metadata["point_in_time"],
        "quantstats": _quantstats(prices),
        "portfolio": _portfolio(service, prices, panel.digest, "HISTORICAL_RECONSTRUCTED"),
    }


def _guards(service: ApplicationService) -> dict:
    dates = [date(2024, 1, i) for i in range(1, 7)]
    rejected = {}
    for label, value in {"nan": float("nan"), "inf": float("inf"), "bool": True}.items():
        try:
            service.optimize_portfolio(
                {"A": [10, 11, value, 13, 14, 12], "B": [2, 3, 2, 4, 3, 2]},
                dates,
                data_quality="FIXTURE",
            )
        except ValueError as exc:
            rejected[label] = "finite positive" in str(exc)
        else:
            rejected[label] = False
    return {
        "status": "PASSED" if all(rejected.values()) else "FAILED",
        "evidence": "NEGATIVE_TEST_SYNTHETIC",
        "rejected": rejected,
    }


def run(output: Path, source: Path | None, cache: Path | None, live: bool) -> dict:
    output = output.resolve()
    if source and output.is_relative_to(source.resolve()):
        raise ValueError("choose an output directory outside the input archive")
    output.mkdir(parents=True, exist_ok=False)
    _isolate(output)
    service = ApplicationService(home=output / "isolated" / "home")
    sec = SecEdgarAdapter(cache_dir=output / "isolated" / "sec").health()
    result: dict[str, Any] = {
        "started_at": datetime.now(UTC).isoformat(),
        "versions": {
            name: _version(name)
            for name in (
                "alphamosaic",
                "openbb-core",
                "openbb-nasdaq",
                "PyPortfolioOpt",
                "quantstats",
                "pandas",
                "numpy",
                "pyarrow",
                "lean",
                "vectorbt",
                "backtrader",
                "finrl",
                "finrlx",
                "tradingagents",
                "ai-hedge-fund",
            )
        },
        "executable_presence_only": {
            cmd: bool(shutil.which(cmd)) for cmd in ("docker", "lean", "wsl", "tradingagents")
        },
        "framework_metadata": service.framework_matrix(),
        "integrations": [
            {
                "name": row.name,
                "test_status": row.test_status,
                "connection": row.connection_status.value,
            }
            for row in IntegrationRegistry().records()
        ],
        "companyfacts": {"status": sec.status.value, "configured": sec.configured, "requests": 0},
        "paid_extensions": "NOT_RUN_ISOLATED",
        "negative_checks": _guards(service),
        "archive": {"status": "NOT_RUN"},
        "openbb": {"status": "NOT_RUN"},
    }
    if source is not None:
        print("Verifying local archive", flush=True)
        result["archive"] = _archive(service, read_panel(source, cache=cache))
    result["openbb"] = _openbb(output / "isolated" / "openbb", live)
    result["ended_at"] = datetime.now(UTC).isoformat()
    (output / "acceptance.json").write_text(json.dumps(result, allow_nan=False, indent=2), "utf8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", nargs="?", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--cache", type=Path)
    parser.add_argument(
        "--live-openbb", action="store_true", help="Request Nasdaq via the isolated OpenBB worker"
    )
    args = parser.parse_args()
    destination = args.output or Path("runtime/adapter-acceptance") / uuid4().hex
    print(destination, flush=True)
    data = run(destination, args.archive, args.cache, args.live_openbb)
    states = {
        "openbb": data["openbb"]["status"],
        "archive": data["archive"]["status"],
        "negative_checks": data["negative_checks"]["status"],
        **{
            k: data["archive"].get(k, {}).get("status", "NOT_RUN")
            for k in ("quantstats", "portfolio")
        },
    }
    print(json.dumps(states))
    if any(state in {"MISMATCH", "FAILED"} for state in states.values()):
        raise SystemExit(1)
    if args.live_openbb and states["openbb"] != "OK":
        raise SystemExit(2)
