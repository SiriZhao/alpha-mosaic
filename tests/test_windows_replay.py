"""Reference arithmetic and the cross-version five-window product contract."""

import json
from datetime import timedelta
from pathlib import Path

import exchange_calendars as xcals
import pytest
from test_study_workflow import CountingHistory

from alphamosaic.core.agent_evidence import MAX_EVIDENCE_BYTES
from alphamosaic.core.service import ApplicationService
from scripts.windows_replay import Record, reconcile


def ledger() -> tuple[Record, dict[str, dict[str, Record]]]:
    """Hand-calculated fixture. The sell is queued before a weekend."""
    buy, sell = "2024-01-05", "2024-01-08"
    prices = {"AAA": {
        buy: {"open": 100, "close": 101},
        sell: {"open": 110, "close": 95},
    }}
    fills = [
        {"session": buy, "quantity": 5, "price": 100.05, "fee": 0.50025,
         "slippage_cost": 0.25, "filled_at": buy + "T14:30:00Z", "fill_id": "a", "order_id": "A"},
        {"session": sell, "quantity": -2, "price": 109.945, "fee": 0.21989,
         "slippage_cost": 0.11, "filled_at": sell + "T14:30:00Z", "fill_id": "b", "order_id": "B"},
    ]
    return {
        "config": {"initial_cash": 1000, "fee_bps": 10, "slippage_bps": 5, "spread_bps": 0},
        "orders": [
            {"order_id": "A", "symbol": "AAA", "quantity": 5, "submitted_at": "2024-01-04T21:00:00Z",
             "eligible_at": buy + "T14:30:00Z"},
            {"order_id": "B", "symbol": "AAA", "quantity": -2, "submitted_at": buy + "T21:00:00Z",
             "eligible_at": sell + "T14:30:00Z"},
        ],
        "cash_ledger": [
            {"event_id": "a", "at": buy + "T14:30:00Z", "kind": "FILL", "symbol": "AAA",
             "amount": -500.75025, "balance": 499.24975},
            {"event_id": "b", "at": sell + "T14:30:00Z", "kind": "FILL", "symbol": "AAA",
             "amount": 219.67011, "balance": 718.91986},
        ],
        "turnover": 500.25 / 1000 + 219.89 / (499.24975 + 550),
        "equity": [
            {"session": buy, "cash": 499.24975, "positions": {"AAA": 5}, "receivables": {},
             "market_values": {"AAA": 505}, "nav": 1004.24975},
            {"session": sell, "cash": 718.91986, "positions": {"AAA": 3}, "receivables": {},
             "market_values": {"AAA": 285}, "nav": 1003.91986},
        ],
        "fills": [{**item, "symbol": "AAA", "spread_cost": 0} for item in fills],
        "fees": 0.72014, "slippage_cost": 0.36, "applied_actions": [], "broker_enabled": False,
        "dividend_entitlements": [], "dividend_payments": [], "unfilled_orders": [],
    }, prices


def test_reference_ledger_uses_independent_prices() -> None:
    actual = reconcile(*ledger())
    assert actual["cost_usd"] == pytest.approx(1.08014)
    assert actual["net_return"] == pytest.approx(0.00391986)
    assert actual["max_drawdown"] == pytest.approx(1003.91986 / 1004.24975 - 1)
    assert actual["final_positions"] == {"AAA": 3}
    assert actual["gross_pnl_usd"]["AAA"] == pytest.approx(5.0)
    assert actual["net_pnl_usd"]["AAA"] == pytest.approx(3.91986)
    assert abs(actual["attribution_residual_usd"]) < 1e-8


@pytest.mark.parametrize(("table", "key", "corruption"), [
    ("fills", "fee", 0.0), ("fills", "price", 109.94), ("fills", "fill_id", "a"),
    ("orders", "submitted_at", "2024-01-08T15:00:00Z"),
    ("orders", "submitted_at", "2024-01-05T20:59:59Z"),
    ("orders", "submitted_at", "2024-01-05T21:00:00"),
    ("orders", "quantity", -3),
    ("orders", "eligible_at", "2024-01-09T14:30:00Z"),
    ("fills", "filled_at", "2024-01-08T14:30:01Z"),
    ("cash_ledger", "event_id", "a"), ("cash_ledger", "amount", 220.0),
    ("cash_ledger", "balance", 718.0),
    ("equity", "cash", 718.80), ("equity", "positions", {"AAA": 2}),
    ("equity", "receivables", {"AAA": 1}), ("equity", "session", "2024-01-05"),
])
def test_reference_ledger_rejects_inconsistent_journals(
    table: str, key: str, corruption: object,
) -> None:
    replay, prices = ledger()
    replay[table][1][key] = corruption
    with pytest.raises(ValueError):
        reconcile(replay, prices)


def test_reference_ledger_reconciles_unfilled_orders_and_turnover() -> None:
    replay, prices = ledger()
    replay["orders"][1]["quantity"] = -3
    replay["unfilled_orders"] = [
        {"order_id": "B", "session": "2024-01-08", "quantity": -1, "symbol": "AAA"},
    ]
    assert reconcile(replay, prices)["unfilled"] == 1
    replay["turnover"] *= 0.5
    with pytest.raises(ValueError, match="turnover"):
        reconcile(replay, prices)


def test_cross_version_five_paired_folds_fit_without_truncation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = CountingHistory()
    sessions = xcals.get_calendar("XNYS").sessions_in_range(
        (provider.now - timedelta(days=800)).date(), provider.sessions[-1],
    )
    provider.sessions = [day.date() for day in sessions[-502:]]
    service = ApplicationService(tmp_path, provider)
    study = service.study(["AAA", "BBB", "CCC"])
    original = service.store.root / study["run_id"] / "sha256.json"
    before = original.read_bytes()
    calls = list(provider.calls)
    monkeypatch.setattr("alphamosaic.core.service.__version__", "new-version")
    for slip in (10.0, 20.0):
        case = service.research_scenario(study["run_id"], fee_bps=10.0, slippage_bps=slip)
        assert case["baseline_recomputed"] and case["status"] == "READY"
        assert case["recorded_baseline"]["metrics"] == study["strategy"]["result"]["metrics"]
        assert not case["paired_folds_truncated"] and len(case["paired_fold_returns"]) == 5
        assert len(json.dumps(case, separators=(",", ":")).encode()) <= MAX_EVIDENCE_BYTES
        assert provider.calls == calls and original.read_bytes() == before
