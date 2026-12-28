"""Synthetic clocks test bookkeeping only. No observations are written to a real home."""

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from alphamosaic.enhanced.forward import (
    PROOFS,
    _inspect,
    calendar,
    observation_status,
    signal_digest,
)
from alphamosaic.enhanced.reference import HOLDOUT, HOLDOUT_ID, PROTOCOL_ID, SPEC


def _row(i: int = 0, parent: str = HOLDOUT_ID) -> dict[str, str]:
    day, prior, opening, close = calendar()[i]
    return {
        "date": day,
        "previous_sha256": parent,
        "protocol": PROTOCOL_ID,
        "holdout": HOLDOUT_ID,
        "candidate": SPEC["primary"],
        "signal_code_sha256": signal_digest(),
        "known_at": prior.isoformat(),
        "decision_at": (prior + timedelta(minutes=1)).isoformat(),
        "open_at": opening.isoformat(),
        "recorded_at": (close + timedelta(minutes=2)).isoformat(),
        **{name: hashlib.sha256(("FIXTURE-" + name).encode()).hexdigest() for name in PROOFS},
    }


def _emit(path: Path, row: dict[str, str]) -> str:
    f = path / (row["date"] + ".json")
    f.write_text(json.dumps(row), encoding="utf-8")
    return hashlib.sha256(f.read_bytes()).hexdigest()


def test_observation_calendar_readonly(tmp_path: Path) -> None:
    check = observation_status(tmp_path)
    assert check["status"] == "NOT_STARTED" and check["observations"] == 0
    assert check["program"] == "AM-20261227-A1-F1" and check["candidate"] == "core_quality"
    assert check["through"] == "2032-12-31" and check["minimum_sessions"] == 20 * 63
    assert check["projected_full_windows"] >= 20 and not list(tmp_path.iterdir())
    assert not check["automatic_unlock"] and check["independent"] == "NOT_VERIFIED"


def test_receipts_do_not_unlock_even_on_simulated_maturity(tmp_path: Path) -> None:
    folder = tmp_path / "archive-observations" / HOLDOUT["id"]
    folder.mkdir(parents=True)
    parent = _emit(folder, _row())
    _emit(folder, _row(1, parent))
    with pytest.raises(ValueError, match="Future"):
        _inspect(tmp_path, now=datetime(2026, 12, 27, tzinfo=UTC))
    before = _inspect(tmp_path, now=datetime(2032, 1, 1, tzinfo=UTC))
    assert before["status"] == "WAITING_FOR_MATURITY" and before["observations"] == 2
    after = _inspect(tmp_path, now=datetime(2033, 1, 1, tzinfo=UTC))
    assert after["status"] == "MATURED_UNVERIFIED" and after["missing_closed_sessions"] > 1200
    assert not after["automatic_unlock"] and not after["returns_viewed"]
    assert after["alpha"] == "NO_DEMONSTRATED_ALPHA"
    _emit(folder, {**_row(), "sptr_sha256": "1" * 64})
    with pytest.raises(ValueError, match="chain"):
        _inspect(tmp_path, now=datetime(2033, 1, 1, tzinfo=UTC))


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("candidate", "large_profit"),
        ("date", "2027-01-01"),
        ("known_at", "2029-12-01T00:00:00Z"),
        ("open_at", "2027-01-04T10:00:00"),
        ("recorded_at", "2026-12-31T01:00:00Z"),
        ("future_return", "1.23"),
        ("inputs_sha256", "incomplete"),
        ("signal_code_sha256", "0" * 64),
    ],
)
def test_invalid_receipts(tmp_path: Path, field: str, bad: str) -> None:
    path = tmp_path / "archive-observations" / HOLDOUT["id"]
    path.mkdir(parents=True)
    _emit(path, {**_row(), field: bad})
    with pytest.raises(ValueError):
        _inspect(tmp_path, now=datetime(2028, 1, 1, tzinfo=UTC))
