"""Inspect sealed *metadata* for an independent observation window, never future P&L.

This module is read-only. It has no collection, trading, unseal or freeze function.
A well-formed local receipt cannot prove custody, availability, or economic results.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

import exchange_calendars as xcals

from alphamosaic.enhanced.reference import HOLDOUT, HOLDOUT_ID, PROTOCOL_ID
from alphamosaic.enhanced.statistics import forward_status

STAMP_FIELDS = ("known_at", "decision_at", "open_at", "recorded_at")
PROOFS = (
    "inputs_sha256",
    "targets_sha256",
    "settlements_sha256",
    "corporate_actions_sha256",
    "sptr_sha256",
    "spy_sha256",
)
HEADERS = {"date", "protocol", "holdout", "previous_sha256", "candidate", "signal_code_sha256"}
KEYS = set(PROOFS) | set(STAMP_FIELDS) | HEADERS


def signal_digest() -> str:
    folder = Path(__file__).parent
    return hashlib.sha256(
        b"\0".join(
            (folder / name).read_bytes().replace(b"\r\n", b"\n")
            for name in ("allocation.py", "signals.py", "archive.py", "../backtesting/selection.py")
        )
    ).hexdigest()


@lru_cache(maxsize=1)
def calendar() -> tuple[tuple[str, datetime, datetime, datetime], ...]:
    first = HOLDOUT["from"]
    last = HOLDOUT["through"]
    x = xcals.get_calendar("XNYS", start="2026-12-01", end="2033-01-31")
    return tuple(
        (
            str(day.date()),
            x.session_close(x.previous_session(day)).to_pydatetime(),
            x.session_open(day).to_pydatetime(),
            x.session_close(day).to_pydatetime(),
        )
        for day in x.sessions_in_range(first, last)
    )


def _timestamp(value: str) -> datetime:
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError("A timestamp has no offset")
    return stamp.astimezone(UTC)


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    if len(pairs) != len(dict(pairs)):
        raise ValueError("Duplicate receipt key")
    return dict(pairs)


def _inspect(root: Path, *, now: datetime) -> dict[str, Any]:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Time zone required")
    dates = calendar()
    rule = signal_digest()
    start = HOLDOUT_ID
    expected = sum(closed <= now for _, _, _, closed in dates)
    plan = {
        "program": HOLDOUT["id"],
        "candidate": HOLDOUT["candidate"],
        "protocol": PROTOCOL_ID,
        "holdout": HOLDOUT_ID,
        "signal_code_sha256": rule,
        "from": HOLDOUT["from"],
        "through": HOLDOUT["through"],
        "earliest_review_utc": HOLDOUT["earliest_review_utc"],
        "calendar": "XNYS_PROJECTION",
        "projected_sessions": len(dates),
        "projected_full_windows": len(dates) // HOLDOUT["window"],
        "minimum_sessions": HOLDOUT["window"] * HOLDOUT["min_windows"],
        "required_metadata": sorted(KEYS),
        "expected_closed_sessions": expected,
        "status": "NOT_STARTED",
        "observations": 0,
        "complete_windows": 0,
        "returns_viewed": False,
        "independent": "NOT_VERIFIED",
        "alpha": "NO_DEMONSTRATED_ALPHA",
        "single_review": "REQUIRES_INDEPENDENT_CUSTODY",
        "automatic_unlock": False,
        "broker_enabled": False,
        "paper_freeze": False,
    }
    folder = root / "archive-observations" / HOLDOUT["id"]
    for path in (folder.parent, folder):
        if (
            path.is_symlink()
            or path.is_junction()
            or not path.resolve().is_relative_to(root.resolve())
        ):
            raise ValueError("Linked receipt directories are not supported")
    if not folder.exists():
        return plan
    files = sorted(folder.iterdir())
    if not files:
        return plan
    if len(files) > expected:
        raise ValueError("Future or extraneous observations")
    issue = None
    for f, (label, prior, opening, close) in zip(files, dates[: len(files)], strict=True):
        if (
            f.name != f"{label}.json"
            or f.is_symlink()
            or f.is_junction()
            or not f.is_file()
            or f.stat().st_size > 4096
        ):
            raise ValueError("Missing, off-calendar or invalid receipt")
        payload = f.read_bytes()
        row = json.loads(payload, object_pairs_hook=_unique)
        if (
            not isinstance(row, dict)
            or set(row) != KEYS
            or not all(isinstance(v, str) for v in row.values())
        ):
            raise ValueError("Expected metadata only")
        if any(
            row[k] != v
            for k, v in {
                "date": label,
                "protocol": PROTOCOL_ID,
                "holdout": HOLDOUT_ID,
                "previous_sha256": start,
                "candidate": HOLDOUT["candidate"],
                "signal_code_sha256": rule,
            }.items()
        ):
            raise ValueError("Altered chain, candidate or protocol")
        if any(not re.fullmatch("[a-f0-9]{64}", row[k]) for k in PROOFS):
            raise ValueError("Missing observation digest")
        known, decision, observed, recorded = (_timestamp(row[k]) for k in STAMP_FIELDS)
        if not (
            known <= decision and prior <= decision < opening == observed < close <= recorded <= now
        ):
            raise ValueError("Impossible observation timing")
        issue = issue or decision
        start = hashlib.sha256(payload).hexdigest()
    plan.update(
        status=forward_status(
            issued_at=issue, due_at=_timestamp(HOLDOUT["earliest_review_utc"]), as_of=now
        ),
        observations=len(files),
        complete_windows=len(files) // HOLDOUT["window"],
        last_session=dates[len(files) - 1][0],
        last_receipt_sha256=start,
        missing_closed_sessions=expected - len(files),
        evidence="LOCAL_METADATA_ONLY",
    )
    return plan


def observation_status(root: Path) -> dict[str, Any]:
    """Server-controlled clock. No caller-supplied timestamps or file paths."""
    try:
        return _inspect(root, now=datetime.now(UTC))
    except (OSError, ValueError, KeyError, TypeError, RecursionError, OverflowError):
        return {
            "status": "BLOCKED",
            "diagnostics": ["INVALID_FORWARD_METADATA_OR_CALENDAR"],
            "automatic_unlock": False,
            "alpha": "NO_DEMONSTRATED_ALPHA",
            "broker_enabled": False,
        }
