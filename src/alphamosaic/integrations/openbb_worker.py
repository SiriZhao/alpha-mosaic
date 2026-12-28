"""Isolated, bounded OpenBB V5 Fetcher SDK bridge; JSON stdin/stdout only.

No ambient OpenBB credentials/configuration are read. OpenBB 2.0.1 still uses
module-level paths; set these in this disposable worker before provider imports.
"""

import asyncio
import contextlib
import importlib
import json
import os
import re
import sys
import warnings
from pathlib import Path
from typing import Any, cast


def _failure(exc: Exception, notices: list[warnings.WarningMessage]) -> tuple[str, str]:
    """Expose only fixed reason codes. Nasdaq wraps network errors in EmptyDataError."""
    detail = " ".join(
        str(item.message)
        for item in notices
        if str(item.message).lower().startswith("no historical prices were returned for ")
    )
    raw = f"{type(exc).__name__} {exc} {detail}".lower()
    if re.search(r"\b429\b|rate[ _-]?limit|too many requests|quota", raw):
        return "QUOTA", "RATE_LIMIT"
    if isinstance(exc, TimeoutError) or "timeout" in raw or "timed out" in raw:
        return "TIMEOUT", "TIMEOUT"
    for reason, patterns in (
        ("DNS", ("dns", "getaddrinfo", "name resolution", "name or service not known")),
        ("TLS", ("certificate", "sslerror", "tls handshake")),
        ("CONNECTION", ("cannot connect", "connection", "unreachable", "socket", "proxyerror")),
    ):
        if any(pattern in raw for pattern in patterns):
            return "NETWORK_ERROR", reason
    if code := re.search(r"\b(401|403|404|408|500|502|503|504)\b", raw):
        return "NETWORK_ERROR", f"HTTP_{code[1]}"
    if "validation" in raw or "jsondecode" in raw or "unexpected mimetype" in raw:
        return "INVALID_DATA", "VALIDATION"
    if "no historical prices were found for" in raw:
        return "EMPTY", "NO_HISTORY"
    if detail or "no historical prices were returned for any symbol" in raw:
        return "UNAVAILABLE", "UPSTREAM_FAILURE"
    if "emptydataerror" in raw or "no results" in raw:
        return "EMPTY", "NO_RESULTS"
    if isinstance(exc, OSError):
        return "NETWORK_ERROR", "CONNECTION"
    if isinstance(exc, (TypeError, ValueError, KeyError)):
        return "INVALID_DATA", "VALIDATION"
    return "UNAVAILABLE", "UPSTREAM_FAILURE"


def initialize(runtime: Path) -> None:
    directory = runtime.resolve() / "openbb-v5"
    directory.mkdir(parents=True, exist_ok=True)
    constants = cast(Any, importlib.import_module("openbb_core.app.constants"))
    constants.OPENBB_DIRECTORY = directory
    constants.USER_SETTINGS_PATH = directory / "user_settings.json"
    constants.SYSTEM_SETTINGS_PATH = directory / "system_settings.json"
    # The official service respects user cache/data preferences. Both are local.
    settings = {
        "credentials": {},
        "preferences": {
            "data_directory": str(directory / "data"),
            "cache_directory": str(directory / "cache"),
        },
        "defaults": {"commands": {}},
    }
    if not constants.USER_SETTINGS_PATH.exists():
        constants.USER_SETTINGS_PATH.write_text(json.dumps(settings), encoding="utf-8")
    if not constants.SYSTEM_SETTINGS_PATH.exists():
        constants.SYSTEM_SETTINGS_PATH.write_text("{}", encoding="utf-8")
    os.environ["OPENBB_AUTO_BUILD"] = "false"


async def fetch(model: str, name: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    module = importlib.import_module(f"openbb_nasdaq.models.{model}")
    fetcher = getattr(module, name)
    results = await fetcher.fetch_data(params=params, credentials={})
    if hasattr(results, "result"):
        results = results.result
    return [row.model_dump(mode="json") for row in results]


async def execute(request: dict[str, Any]) -> dict[str, Any]:
    operation = request["operation"]
    if operation == "universe":
        rows: list[dict[str, Any]] = []
        for exchange in ("nasdaq", "nyse", "amex"):
            data = await fetch(
                "equity_screener", "NasdaqEquityScreenerFetcher", {"exchange": exchange}
            )
            rows.extend([{**row, "exchange": exchange.upper()} for row in data])
        return {"rows": rows}
    if operation == "history":
        symbol = request["symbol"]
        etf = symbol in {"SPY", "QQQM"}
        history = await fetch(
            "etf_historical" if etf else "equity_historical",
            "NasdaqEtfHistoricalFetcher" if etf else "NasdaqEquityHistoricalFetcher",
            {"symbol": symbol, "start_date": request["start"], "end_date": request["end"]},
        )
        profile = await fetch(
            "etf_info" if etf else "equity_info",
            "NasdaqEtfInfoFetcher" if etf else "NasdaqEquityInfoFetcher",
            {"symbol": symbol},
        )
        fundamental: dict[str, Any] = {}
        errors: list[str] = []
        if request.get("fundamentals") and not etf:
            for model, name in (
                ("income_statement", "NasdaqIncomeStatementFetcher"),
                ("financial_ratios", "NasdaqFinancialRatiosFetcher"),
            ):
                try:
                    rows = await fetch(
                        model, name, {"symbol": symbol, "limit": 1, "period": "annual"}
                    )
                    if not rows:
                        errors.append(f"{model}: EMPTY")
                        continue
                    row = rows[0]
                    if str(row.get("symbol", symbol)).upper() != symbol or row.get(
                        "currency"
                    ) not in {None, "USD"}:
                        errors.append(f"{model}: IDENTITY_OR_CURRENCY_MISMATCH")
                        continue
                    # The pinned SDK uses period_ending, not the OHLCV field date.
                    period = row.get("period_ending")
                    if not period or row.get("fiscal_period") not in {None, "annual"}:
                        errors.append(f"{model}: PERIOD_ALIGNMENT_NOT_VERIFIED")
                    elif model == "income_statement":
                        fundamental = {
                            "date": period,
                            "revenue": row.get("revenue"),
                            "net_income": row.get("net_income"),
                        }
                    elif period == fundamental.get("date"):
                        fundamental["return_on_equity"] = row.get("return_on_equity")
                    else:
                        errors.append("financial_ratios: PERIOD_ALIGNMENT_NOT_VERIFIED")
                except Exception as exc:
                    category, reason = _failure(exc, [])
                    errors.append(f"{model}: {category} {reason}")
                    if category in {"QUOTA", "TIMEOUT", "NETWORK_ERROR"}:
                        break
        return {
            "rows": history,
            "profile": profile,
            "fundamentals": fundamental,
            "diagnostics": errors,
        }
    if operation == "index":
        return {
            "rows": await fetch(
                "index_historical", "NasdaqIndexHistoricalFetcher", request["params"]
            )
        }
    raise ValueError("unsupported worker operation")


def main() -> None:
    with warnings.catch_warnings(record=True) as notices:
        warnings.simplefilter("always")
        try:
            request = json.load(sys.stdin)
            with contextlib.redirect_stdout(sys.stderr):
                initialize(Path(request["runtime"]))
                result = asyncio.run(asyncio.wait_for(execute(request), timeout=request["timeout"]))
            payload = json.dumps({"status": "OK", **result}, allow_nan=False)
        except Exception as exc:
            category, reason = _failure(exc, notices)
            payload = json.dumps({"status": "ERROR", "error_type": category, "error": reason})
    print(payload)


if __name__ == "__main__":
    main()
