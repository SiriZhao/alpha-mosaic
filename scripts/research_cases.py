"""Run the three bounded v0.3.0 research cases against current data."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from alphamosaic.evaluation.quantstats_adapter import QuantStatsAdapter
from alphamosaic.integrations.tradingagents_cli import TradingAgentsCLIAdapter
from alphamosaic.portfolio.pypfopt_adapter import PyPortfolioOptAdapter
from alphamosaic.providers.openbb import OpenBBDataProvider
from alphamosaic.providers.sec_edgar import SecEdgarAdapter


def _hash(value: object) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()


def _series(batch: Any) -> dict[str, float]:
    return {item.session.isoformat(): float(item.close) for item in batch.bars}


def _evidence(batch: Any) -> dict[str, Any]:
    return {
        "status": batch.status.value,
        "bar_count": len(batch.bars),
        "sources": [item.model_dump(mode="json") for item in batch.evidence],
        "quality": sorted({item.data_quality.value for item in batch.bars}),
        "adjustment_policy": sorted({item.adjustment_policy for item in batch.bars}),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=365)
    parser.add_argument("--output-root", type=Path, default=Path("reports") / "cases")
    args = parser.parse_args()
    if not 30 <= args.days <= 1000:
        raise SystemExit("--days must be between 30 and 1000")
    started = datetime.now(UTC)
    run_id = started.strftime("%Y%m%dT%H%M%SZ")
    output = args.output_root.resolve() / run_id
    if output.exists():
        raise SystemExit(f"refusing to overwrite existing case directory: {output}")
    output.mkdir(parents=True, exist_ok=False)
    provider = OpenBBDataProvider(output / "openbb", timeout=20)
    end = date.today()
    start = end - timedelta(days=args.days)
    symbols = ("NVDA", "SPY", "QQQM")
    batches = {symbol: provider.history(symbol, start, end) for symbol in symbols}
    prices = {symbol: _series(batch) for symbol, batch in batches.items()}
    common_dates = sorted(set.intersection(*(set(series) for series in prices.values())))
    if len(common_dates) < 3:
        common_dates = []
    aligned_prices = {
        symbol: [prices[symbol][session] for session in common_dates]
        for symbol in symbols
    }
    aligned_dates = [date.fromisoformat(session) for session in common_dates]
    returns = {
        symbol: pd.Series(
            [aligned_prices[symbol][index] / aligned_prices[symbol][index - 1] - 1 for index in range(1, len(common_dates))],
            index=pd.to_datetime(aligned_dates[1:]),
        )
        for symbol in symbols
    }
    quantstats = QuantStatsAdapter()
    case_b = {
        "status": "COMPUTED" if returns and all(len(series) >= 2 for series in returns.values()) else "DATA_INSUFFICIENT",
        "return_basis": "PRICE",
        "symbols": list(symbols),
        "common_date_start": common_dates[0] if common_dates else None,
        "common_date_end": common_dates[-1] if common_dates else None,
        "observation_count": len(common_dates),
        "metrics": {symbol: quantstats.metrics(series) for symbol, series in returns.items()},
        "correlation": pd.DataFrame(returns).corr().to_dict() if returns else {},
        "limitations": [
            "descriptive historical statistics are not future-return forecasts",
            "current provider history is reconstructed and does not certify PIT, delisting or corporate-action completeness",
        ],
    }
    agent = TradingAgentsCLIAdapter(output / "tradingagents")
    capabilities = agent.discover()
    inspection = agent.inspect()
    sec_health = SecEdgarAdapter(output / "sec").health()
    nvda_batch = batches["NVDA"]
    case_a = {
        "status": "PARTIAL",
        "objective": "NVIDIA comprehensive research",
        "market_data": _evidence(nvda_batch),
        "fundamentals": {
            "status": sec_health.status.value,
            "source": "SEC EDGAR companyfacts",
            "diagnostics": list(sec_health.diagnostics),
        },
        "tradingagents": {
            "adapter_present": True,
            "discover": {
                "status": capabilities.status,
                "details": capabilities.details,
                "diagnostics": list(capabilities.diagnostics),
            },
            "inspect": {
                "status": inspection.status,
                "details": inspection.details,
                "diagnostics": list(inspection.diagnostics),
            },
            "model_call": "NOT_RUN",
        },
        "evidence_boundary": "market observations are provider evidence; Agent narrative is MODEL_INFERENCE only",
        "missing": ["SEC contact User-Agent and filing call", "authenticated TradingAgents CLI call", "multi-Agent disagreement"],
    }
    case_c = {
        "status": "DATA_INSUFFICIENT" if not aligned_dates else "COMPUTED",
        "objective": "simulated portfolio optimization",
        "input_quality": "REAL_RECONSTRUCTED" if aligned_dates else "MISSING",
        "assets": list(symbols),
        "date_start": aligned_dates[0].isoformat() if aligned_dates else None,
        "date_end": aligned_dates[-1].isoformat() if aligned_dates else None,
        "input_hash": _hash({"dates": common_dates, "prices": aligned_prices}),
        "result": None,
    }
    if aligned_dates:
        source_references = {
            symbol: (
                batches[symbol].evidence[0].source_url
                if batches[symbol].evidence
                else "MISSING"
            )
            for symbol in symbols
        }
        case_c["result"] = PyPortfolioOptAdapter().optimize_min_volatility(
            aligned_prices,
            aligned_dates,
            lower_bound=0.0,
            upper_bound=0.8,
            data_quality="REAL_RECONSTRUCTED",
            source_references=source_references,
        )
    payload = {
        "run_id": run_id,
        "started_at": started.isoformat(),
        "finished_at": datetime.now(UTC).isoformat(),
        "window": {"start": start.isoformat(), "end": end.isoformat(), "days": args.days},
        "provider_health": provider.health().model_dump(mode="json"),
        "cases": {"A_NVDA": case_a, "B_SPY_QQQM_NVDA": case_b, "C_PORTFOLIO": case_c},
        "input_prices": {"dates": common_dates, "prices": aligned_prices},
        "input_hash": _hash({"dates": common_dates, "prices": aligned_prices}),
        "broker_enabled": False,
    }
    (output / "cases.json").write_text(json.dumps(payload, indent=2, allow_nan=False, default=str), encoding="utf-8")
    (output / "prices.json").write_text(json.dumps(payload["input_prices"], indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps({"status": "READY", "run_id": run_id, "path": str(output), "common_observations": len(common_dates)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
