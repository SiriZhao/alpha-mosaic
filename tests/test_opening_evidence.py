"""Contract examples only: synthetic data exercising the non-fixture trust boundary."""

from datetime import timedelta

import exchange_calendars as xcals
import pytest
from test_renaissance_accounting import flat_dataset

from alphamosaic.backtesting.models import OpeningExecutionEvidence, ReplayConfig
from alphamosaic.backtesting.replay import PaperReplayEngine
from alphamosaic.backtesting.strategies import StrategyRegistry
from alphamosaic.core.contracts import DataQuality
from alphamosaic.data.datasets import DatasetStore
from alphamosaic.evaluation.trades import analyze_trades
from alphamosaic.experiments.runner import subset


def _contract_example():
    data = flat_dataset(3)
    calendar = xcals.get_calendar("XNYS")
    opening = []
    for symbol, rows in data.bars.items():
        data.bars[symbol] = [bar.model_copy(update={"data_quality": DataQuality.HISTORICAL}) for bar in rows]
        for bar in rows:
            at = calendar.session_open(bar.session).to_pydatetime()
            opening.append(OpeningExecutionEvidence(
                symbol=symbol, session=bar.session, observed_at=at, known_at=at,
                trading_state="OPEN", raw_price=bar.open, source="test protocol double",
                source_event_id=f"{symbol}:{bar.session}", license_scope="test-only", reviewer="test operator",
            ))
    return data.model_copy(update={"historical_universe_verified": True,
        "corporate_actions_complete": True, "opening_evidence": opening})


def _run(data):
    return PaperReplayEngine().run(
        data, StrategyRegistry().get("buy_and_hold"), "buy_and_hold",
        ReplayConfig(initial_cash=10_000, fee_bps=0, slippage_bps=0),
    )


@pytest.mark.parametrize("damage,error", [
    ("missing", "complete reviewed opening"),
    ("duplicate", "duplicate"),
    ("late", "available"),
    ("stale", "observed"),
    ("halted", "trading state"),
    ("price", "RAW daily open"),
    ("license", "provenance"),
])
def test_strict_replay_rejects_unusable_opening_evidence(damage, error):
    data = _contract_example()
    rows = data.opening_evidence
    item = rows[1]
    if damage == "missing":
        rows.pop(1)
    elif damage == "duplicate":
        rows.append(item)
    else:
        rows[1] = item.model_copy(update={
            "late": {"known_at": item.known_at + timedelta(microseconds=1)},
            "stale": {"observed_at": item.observed_at - timedelta(minutes=1)},
            "halted": {"trading_state": "HALTED"},
            "price": {"raw_price": 99},
            "license": {"license_scope": "NOT_VERIFIED"},
        }[damage])
    with pytest.raises(ValueError, match=error):
        _run(data)


def test_reviewed_opening_contract_survives_storage_and_symbol_selection(tmp_path):
    data = _contract_example()
    store = DatasetStore(tmp_path)
    dataset_id = store.save(data)["dataset_id"]
    loaded = store.load(dataset_id)
    assert loaded == data
    selected = subset(loaded, ["AAA"])
    result = _run(selected)
    (fill,) = result.fills
    open_record = selected.opening_evidence[1]
    assert (fill.symbol, fill.filled_at, fill.price, fill.quantity) == (
        "AAA", open_record.known_at, open_record.raw_price, 100,
    )
    assert analyze_trades(result, selected)["reconciliation"]["status"] == "PASSED"
    without_open = selected.model_copy(update={"opening_evidence": []})
    assert analyze_trades(result, without_open)["status"] == "BLOCKED"

    conflicting = selected.model_copy(deep=True)
    bar = conflicting.bars["AAA"][1]
    conflicting.bars["AAA"][1] = bar.model_copy(update={"open": 120.0, "high": 121.0})
    conflicting.opening_evidence[1] = open_record.model_copy(update={"raw_price": 120.0})
    audit = analyze_trades(result, conflicting)
    assert audit["status"] == "BLOCKED"
    assert "opening fill price" in audit["reason"]


def test_reconstructed_replay_remains_explicitly_diagnostic():
    data = _contract_example().model_copy(update={
        "mode": "RECONSTRUCTED_DIAGNOSTIC", "opening_evidence": [],
    })
    result = _run(data)
    assert result.fills and result.acceptance == "REAL_RECONSTRUCTED"
    assert "REVIEWED_SCHEDULED_OPEN_PRICE_AND_TRADING_STATE" not in result.diagnostics
