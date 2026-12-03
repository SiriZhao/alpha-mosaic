"""Playback prerequisites for strict real scheduled-open fills."""

from datetime import date

import exchange_calendars as xcals

from alphamosaic.backtesting.models import OpeningExecutionEvidence, ReplayDataset
from alphamosaic.core.contracts import DataQuality


def require_opening_evidence(data: ReplayDataset) -> dict[tuple[str, date], OpeningExecutionEvidence]:
    """Qualify input evidence, not fill capacity or the provider's review claims."""
    if data.mode != "STRICT_PIT" or all(
        bar.data_quality == DataQuality.FIXTURE for bars in data.bars.values() for bar in bars
    ):
        return {}

    expected = {(symbol, bar.session): bar for symbol, bars in data.bars.items() for bar in bars}
    reviewed = {}
    event_ids = set()
    calendar = xcals.get_calendar("XNYS")
    for item in data.opening_evidence:
        key = (item.symbol, item.session)
        bar = expected.get(key)
        event_id = (item.source.strip(), item.source_event_id.strip())
        if bar is None or key in reviewed or event_id in event_ids:
            raise ValueError("opening evidence has unknown or duplicate identity")
        event_ids.add(event_id)
        if any(not text.strip() or text.strip().upper() in {"UNKNOWN", "NOT_VERIFIED", "FIXTURE"}
               for text in (*event_id, item.license_scope, item.reviewer)):
            raise ValueError("opening evidence needs source, license and review provenance")
        opened = calendar.session_open(item.session).to_pydatetime()
        if item.observed_at != opened or item.known_at != opened or item.known_at > data.cutoff:
            raise ValueError("opening evidence must be observed and available at the scheduled open")
        if item.trading_state != "OPEN":
            raise ValueError("opening evidence does not support an open trading state")
        if bar.adjustment_policy != "RAW" or item.raw_price != bar.open:
            raise ValueError("opening evidence conflicts with the RAW daily open")
        reviewed[key] = item
    if reviewed.keys() != expected.keys():
        raise ValueError("strict real replay requires complete reviewed opening evidence")
    return reviewed
