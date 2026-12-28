"""Reconcile three cost cases on one verified raw-price report, offline.

Use the installed wheel's Python with -I. This verifier covers the continuous
paper ledger without corporate-action events. The independent 63-session folds
reset cash. Their statistics must never be read as the continuous account.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import shutil
import sys
import time
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import exchange_calendars as xcals

from alphamosaic import __version__
from alphamosaic.core.service import ApplicationService

Record = dict[str, Any]
FILES = {"report.json", "study.json", "replay.json", "report.md", "study.md"}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(folder: Path, pin: str) -> None:
    if not re.fullmatch("[a-f0-9]{32}", folder.name):
        raise ValueError("Expected a saved study directory")
    index = folder / "sha256.json"
    if index.is_symlink() or digest(index) != pin:
        raise ValueError("Untrusted snapshot manifest")
    files = json.loads(index.read_bytes())
    if set(files) != FILES:
        raise ValueError("Require a study with a checksummed replay ledger")
    for key in FILES:
        item = folder / key
        if item.is_symlink() or digest(item) != files[key]:
            raise ValueError("Study bytes do not match the pinned manifest")


def close(left: float, right: float, label: str) -> None:
    if not (math.isfinite(left) and math.isfinite(right)
            and math.isclose(left, right, abs_tol=1e-8, rel_tol=1e-12)):
        raise ValueError(f"Ledger mismatch in {label}")


def reconcile_orders(replay: Record) -> dict[str, Record]:
    """Reconcile submitted quantities and next-session execution on the US market calendar."""
    calendar = xcals.get_calendar("XNYS")
    orders = {row["order_id"]: row for row in replay["orders"]}
    if len(orders) != len(replay["orders"]):
        raise ValueError("Duplicate order")
    remaining: dict[str, float] = {}
    for key, order in orders.items():
        submitted = datetime.fromisoformat(order["submitted_at"])
        eligible = datetime.fromisoformat(order["eligible_at"])
        if submitted.utcoffset() is None or eligible.utcoffset() is None:
            raise ValueError("Unzoned order timestamp")
        decision = submitted.astimezone(UTC).date().isoformat()
        next_open = calendar.session_open(calendar.next_session(decision)).to_pydatetime()
        if (submitted < calendar.session_close(decision).to_pydatetime() or submitted >= next_open
                or eligible != next_open):
            raise ValueError("Order does not use the close and next XNYS open")
        remaining[key] = order["quantity"]
    for event in [*replay["fills"], *replay["unfilled_orders"]]:
        key = event["order_id"]
        if (key not in orders or remaining[key] * event["quantity"] <= 0
                or abs(event["quantity"]) > abs(remaining[key]) + 1e-8):
            raise ValueError("Unknown or inconsistent order quantity")
        eligible = datetime.fromisoformat(orders[key]["eligible_at"])
        if (event["session"] != eligible.astimezone(UTC).date().isoformat()
                or event["symbol"] != orders[key]["symbol"]):
            raise ValueError("Order symbol or date differs")
        remaining[key] -= event["quantity"]
    for quantity in remaining.values():
        close(quantity, 0.0, "unexplained order quantity")
    return orders


def reconcile(replay: Record, prices: dict[str, dict[str, Record]]) -> Record:
    """Rebuild cash and holdings from raw opening marks, not the engine's fill prices."""
    cfg = replay["config"]
    if (cfg["spread_bps"] or replay["applied_actions"] or replay["dividend_entitlements"]
            or replay["dividend_payments"] or replay["broker_enabled"]):
        raise ValueError("Expected a zero-spread paper diagnostic without action events")
    by_day: dict[str, list[Record]] = defaultdict(list)
    orders = reconcile_orders(replay)
    fills = replay["fills"]
    ledger = {row["event_id"]: row for row in replay["cash_ledger"]}
    if (len({r["fill_id"] for r in fills}) != len(fills) or len(ledger) != len(fills)
            or len(ledger) != len(replay["cash_ledger"])):
        raise ValueError("Duplicate or absent fill / cash entry")
    for fill in fills:
        by_day[fill["session"]].append(fill)
    holdings: dict[str, float] = defaultdict(float)
    gross_cash: dict[str, float] = defaultdict(float)
    costs: dict[str, float] = defaultdict(float)
    cash = peak = nav = cfg["initial_cash"]
    drawdown = fee = slip = turnover = 0.0
    last = ""
    for row in replay["equity"]:
        date = row["session"]
        if date <= last or row["receivables"]:
            raise ValueError("Out-of-order session or unsupported receivables")
        last = date
        opening_equity = cash + sum(
            units * prices[symbol][date]["open"] for symbol, units in holdings.items() if units
        )
        for fill in by_day.pop(date, []):
            symbol, quantity = fill["symbol"], fill["quantity"]
            order = orders[fill["order_id"]]
            decision = datetime.fromisoformat(order["submitted_at"])
            eligible = datetime.fromisoformat(order["eligible_at"])
            filled = datetime.fromisoformat(fill["filled_at"])
            if not (decision < eligible == filled and decision.date() < filled.date()
                    and filled.date().isoformat() == date and symbol == order["symbol"] and quantity):
                raise ValueError("Execution precedes decision or uses wrong symbol")
            opening = prices[symbol][date]["open"]
            gross = opening * quantity
            impact = abs(gross) * cfg["slippage_bps"] / 10000
            execution = gross + impact
            commission = abs(execution) * cfg["fee_bps"] / 10000
            close(fill["price"], execution / quantity, "opening price")
            close(fill["fee"], commission, "commission")
            close(fill["slippage_cost"], impact, "slippage")
            close(fill["spread_cost"], 0, "spread")
            fee += commission
            slip += impact
            cash -= execution + commission
            turnover += abs(execution) / opening_equity
            gross_cash[symbol] -= gross
            costs[symbol] += commission + impact
            entry = ledger.pop(fill["fill_id"], None)
            if (not entry or entry["kind"] != "FILL" or entry["symbol"] != symbol
                    or datetime.fromisoformat(entry["at"]) != filled):
                raise ValueError("Cash entry identity mismatch")
            close(entry["amount"], -execution - commission, "cash debit")
            close(entry["balance"], cash, "cash balance")
            holdings[symbol] += quantity
            if cash < -1e-8 or holdings[symbol] < -1e-8:
                raise ValueError("Borrowing or short position")
        if not (set(row["positions"]) | set(row["market_values"])) <= set(prices):
            raise ValueError("Unexpected holding")
        close(cash, row["cash"], "cash")
        nav = cash
        for symbol in prices:
            units = holdings[symbol]
            close(units, row["positions"].get(symbol, 0), "shares")
            marked = units * prices[symbol][date]["close"] if units else 0.0
            close(marked, row["market_values"].get(symbol, 0), "market value")
            nav += marked
        close(nav, row["nav"], "NAV")
        peak = max(peak, nav)
        drawdown = min(drawdown, nav / peak - 1)
    if by_day or ledger or not last:
        raise ValueError("Missing valuation day")
    close(fee, replay["fees"], "total fees")
    close(slip, replay["slippage_cost"], "total slippage")
    close(turnover, replay["turnover"], "two-sided turnover")
    gross_pnl = {s: gross_cash[s] + (
        holdings[s] * prices[s][last]["close"] if holdings[s] else 0
    ) for s in prices}
    net_pnl = {s: gross_pnl[s] - costs[s] for s in prices}
    residual = nav - cfg["initial_cash"] - sum(net_pnl.values())
    close(residual, 0.0, "net P&L attribution")
    return {"fees_usd": fee, "slippage_usd": slip, "cost_usd": fee + slip,
            "turnover_two_sided": turnover, "gross_pnl_usd": gross_pnl, "net_pnl_usd": net_pnl,
            "attribution_residual_usd": residual,
            "max_drawdown": drawdown, "net_return": nav / cfg["initial_cash"] - 1,
            "final_cash": cash, "final_nav": nav, "final_positions": dict(holdings),
            "fills": len(fills), "unfilled": len(replay["unfilled_orders"]),
            "days": len(replay["equity"])}


def compare(service: ApplicationService, run_id: str, rows: dict[str, list[Record]]) -> Record:
    study = service.study_report(run_id)
    if (study["status"] != "COMPLETED" or study["acceptance"] != "REAL_DATA"
            or study["freeze_requested"] or study["frozen_signal_ids"]
            or study["parameters"]["fee_bps"] != 10 or study["parameters"]["slippage_bps"] != 5):
        raise ValueError("Complete, unfrozen real-history study at 10 + 5 bp required")
    source = service._study_scan(study)
    batches = service._study_batches(source)
    universe = source.universe_symbols
    prices = {}
    for symbol in universe:
        bars = batches[symbol].bars
        if any(bar.adjustment_policy != "RAW" or bar.symbol != symbol for bar in bars):
            raise ValueError("Expected aligned raw history")
        prices[symbol] = {str(bar.session): {"open": bar.open, "close": bar.close} for bar in bars}
        if len(prices[symbol]) != len(bars):
            raise ValueError("Duplicate daily mark")
    strategy = study["parameters"]["strategy"]
    scenarios = {}
    baseline: list[Record] = []
    base_folds: list[Record] = []
    for slip in (5, 10, 20):
        cost = 10 + slip
        case = service.research_scenario(run_id, fee_bps=10.0, slippage_bps=float(slip))
        if case["status"] != "READY" or case["paired_folds_truncated"]:
            raise ValueError("Missing or truncated scenario")
        config = service._study_config(strategy, 10.0, float(slip))
        full = service._replay(universe, batches, source.cutoff, strategy, config,
                               True, False, time.monotonic())["result"]
        replay = full["replay"]
        verified = reconcile(replay, prices)
        public = case["scenario"]
        close(public["total_execution_cost_usd"], verified["cost_usd"], "scenario cost")
        close(public["metrics"]["max_drawdown"], verified["max_drawdown"], "scenario drawdown")
        close(public["metrics"]["return"], verified["net_return"], "scenario return")
        if slip == 5:
            baseline = replay["equity"]
            base_folds = full["walk_forward"]["folds"]
            saved = study["strategy"]["result"]
            close(saved["metrics"]["return"], verified["net_return"], "saved baseline")
            close(saved["total_execution_cost_usd"], verified["cost_usd"], "saved costs")
        changed = 0
        for initial, row in zip(baseline, replay["equity"], strict=True):
            if initial["session"] != row["session"]:
                raise ValueError("Valuation dates changed")
            changed += initial["positions"] != row["positions"]
            rows["daily"].append({"one_way_bp": cost, "date": row["session"],
                                  "nav": row["nav"], "cash": row["cash"],
                                  "nav_change_vs_15": row["nav"] - initial["nav"],
                                  "cash_change_vs_15": row["cash"] - initial["cash"]})
            for symbol in universe:
                before = initial["positions"].get(symbol, 0)
                units = row["positions"].get(symbol, 0)
                rows["positions"].append({
                    "one_way_bp": cost, "date": row["session"], "symbol": symbol, "shares": units,
                    "delta_shares_vs_15": units - before,
                    "usd": row["market_values"].get(symbol, 0),
                })
        for key in ("fills", "unfilled_orders"):
            rows[key].extend({"one_way_bp": cost, **item} for item in replay[key])
        windows = full["walk_forward"]["folds"]
        for orig, fold, pair in zip(base_folds, windows, case["paired_fold_returns"], strict=True):
            if (orig["test_start"] != fold["test_start"] or pair["start"] != fold["test_start"]
                    or orig["test_end"] != fold["test_end"] or pair["end"] != fold["test_end"]):
                raise ValueError("Window dates changed")
            close(pair["scenario"], fold["metrics"]["return"], "window return")
            close(pair["baseline"], orig["metrics"]["return"], "window baseline")
            close(pair["benchmarks"]["SPY"], fold["benchmarks"]["SPY"]["return"], "SPY")
            rows["windows"].append({
                "one_way_bp": cost, "start": pair["start"], "end": pair["end"],
                "observations": fold["observations"], "net_return": pair["scenario"],
                "delta_vs_15": pair["scenario"] - pair["baseline"],
                "spy_price_return": pair["benchmarks"]["SPY"], "fills": fold["fills"],
                "max_drawdown": fold["metrics"]["max_drawdown"],
                "fees_usd": fold["fees_usd"], "slippage_usd": fold["slippage_cost_usd"],
                "cost_usd": fold["total_execution_cost_usd"],
            })
        reference = scenarios.get("15", verified)
        gross_delta = sum(verified["gross_pnl_usd"].values()) - sum(reference["gross_pnl_usd"].values())
        added_cost = verified["cost_usd"] - reference["cost_usd"]
        close(gross_delta - added_cost, verified["final_nav"] - reference["final_nav"], "NAV change")
        scenarios[str(cost)] = {
            **verified, "positions_changed_days": changed, "paired_windows": len(windows),
            "gross_pnl_change_vs_15_usd": gross_delta, "additional_cost_vs_15_usd": added_cost,
            "window_compound": public["walk_forward"]["pooled_metrics"]["return"],
            "scenario_compact_bytes": len(json.dumps(case, separators=(",", ":")).encode()),
        }
    filing = service.research_scenario(run_id, strategy="filing_strength")
    candidate = filing["scenario"]
    if not any(batches[s].fundamentals for s in universe):
        if (filing["status"] != "DEGRADED" or candidate["metrics"] is not None
                or "NEED_TWO_DATED_10K_HISTORIES" not in candidate["diagnostics"]):
            raise ValueError("A source without filings passed as a filing study")
    return {"run_id": run_id, "cutoff": source.cutoff.isoformat(), "study_version": study["version"],
            "runtime": __version__, "strategy": strategy, "cases": scenarios,
            "filing_strength": {"status": filing["status"],
                                "diagnostics": candidate["diagnostics"],
                                "missing": candidate["provider_failures"]}}


def run(snapshot: Path, pin: str, output: Path) -> Record:
    verify(snapshot, pin)
    if output.resolve().is_relative_to(snapshot.resolve()):
        raise ValueError("Choose an isolated output")
    output.mkdir(parents=True, exist_ok=False)
    copy = output / "private" / "reports" / snapshot.name
    copy.mkdir(parents=True, exist_ok=False)
    for name in FILES | {"sha256.json"}:
        shutil.copyfile(snapshot / name, copy / name)
    verify(copy, pin)
    records: dict[str, list[Record]] = defaultdict(list)
    service = ApplicationService(home=copy.parent.parent)
    report = compare(service, snapshot.name, records)
    verify(snapshot, pin)
    verify(copy, pin)
    outputs = {}
    for key, rows in records.items():
        if not rows:
            continue
        path = output / (key + ".csv")
        with path.open("x", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        outputs[path.name] = {"rows": len(rows), "sha256": digest(path)}
    return {**report, "status": "PASS", "files": outputs, "origin_manifest": pin,
            "verified_at": datetime.now(UTC).isoformat(), "verification_id": uuid4().hex,
            "snapshot_unchanged": True, "data": "HISTORICAL_RECONSTRUCTED",
            "limitations": ["Raw daily prices. Corporate actions and PIT coverage unverified.",
                            "Each validation window resets cash. SPY price returns exclude dividends.",
                            "Independent arithmetic verifies journal entries only."],
            "alpha": "NO_DEMONSTRATED_ALPHA"}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--snapshot-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    attempts = []

    def no_market_access(event: str, _arguments: tuple[Any, ...]) -> None:
        if event in {"socket.connect", "socket.getaddrinfo", "socket.gethostbyname"}:
            attempts.append(event)
            raise RuntimeError("Network disabled in the standalone replay verifier")

    sys.addaudithook(no_market_access)
    report = run(args.snapshot.resolve(), args.snapshot_sha256, args.output)
    if attempts:
        raise RuntimeError("Unexpected Python socket activity")
    report["python_socket_attempts"] = len(attempts)
    with (args.output / "result.json").open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
