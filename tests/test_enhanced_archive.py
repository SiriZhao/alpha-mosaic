"""The archive loader must fail closed on revisions and preserve explicit gaps."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from datetime import UTC, date, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from alphamosaic.enhanced import archive


def _row() -> dict:
    return dict(
        cik=320193,
        accession="0000320193-24-000001",
        period=date(2023, 12, 31),
        prior_period=date(2022, 12, 31),
        filed=date(2024, 2, 2),
        accepted_at=datetime(2024, 2, 2, 21, 30, tzinfo=UTC),
        retrieved_at=datetime(2026, 1, 1, tzinfo=UTC),
        assets=100.0,
        income=12.0,
        prior_income=10.0,
        source="SEC_FSDS",
    )


def _panel() -> archive.Panel:
    days = pd.DatetimeIndex(["2024-02-02", "2024-02-05", "2024-02-06", "2024-04-16"])
    return archive.Panel(
        days=days,
        symbols=["AAPL", "DIS"],
        prices=np.ones((4, 2)),
        spy=np.ones(4),
        member=np.asarray([[True, True], [True, True], [False, True], [True, True]]),
        tradable=np.ones((4, 2), dtype=bool),
        filings={320193: [_row()]},
        links={
            date(2024, 2, 1): {"AAPL": 320193, "DIS": 1001039},
            date(2024, 2, 5): {"AAPL": 320193, "DIS": 1744489},
        },
        industry={
            date(2024, 2, 1): {"AAPL": "Information Technology", "DIS": "Utilities"},
            date(2024, 2, 5): {"DIS": "Communication Services"},
        },
    )


def test_prior_map_and_original_filing_are_joined_strictly_by_time_and_identity():
    p = _panel()
    assert p.eligible(0) == {}  # Not usable on filing day.
    assert p.identities(1) == {"AAPL": 320193}  # Same-day change to DIS cannot enter yet.
    assert p.sectors(1) == {"AAPL": "Information Technology"}
    assert p.sectors(2) == {"DIS": "Communication Services"}
    assert p.eligible(1)["AAPL"].known_at == datetime(2024, 2, 3, 5, tzinfo=UTC)
    assert p.eligible(2) == {}  # AAPL not a member.
    with pytest.raises(ValueError, match="stale CIK"):
        p.eligible(3)
    with pytest.raises(IndexError):
        p.eligible(-1)
    with pytest.raises(ValueError, match="universe"):
        p.identities(1, "unknown")


def test_crosswalk_screen_uses_only_earlier_published_maps():
    p = _panel()
    p.links[date(2024, 2, 6)] = {"DIS": 999}
    assert p.identity_conflicts(1, 2) == set()
    assert p.identity_conflicts(2, 2) == {"DIS"}
    assert p.identity_conflicts(2, 1) == set()
    with pytest.raises(ValueError, match="history"):
        p.identity_conflicts(1, 3)


def test_ambiguity_and_future_perturbation():
    p = _panel()
    baseline = p.eligible(1)
    future = {
        **_row(),
        "filed": date(2024, 3, 1),
        "accession": "0000320193-24-000009",
        "income": -30.0,
    }
    p.filings[320193].append(future)
    p.links[date(2024, 2, 5)].clear()
    p.prices[2:] *= 10000
    assert p.eligible(1) == baseline
    p.filings[320193].append({**_row(), "accession": "0000320193-24-000002"})
    assert p.eligible(1) == {}


def test_manifest_rejects_missing_revised_and_outside_paths(tmp_path: Path):
    root = tmp_path / "snapshot"
    root.mkdir()
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"sha256": {"part": hashlib.sha256(b"test").hexdigest()}}))
    with pytest.raises(ValueError, match="missing"):
        archive.verify_files(root, manifest)
    (root / "part").write_bytes(b"test")
    progress = []
    archive.verify_files(root, manifest, progress=progress.append)
    assert progress == ["SHA-256 manifest.json 1/1"]
    (root / "part").write_bytes(b"tes")
    with pytest.raises(ValueError, match="revised or truncated"):
        archive.verify_files(root, manifest)
    manifest.write_text(json.dumps({"sha256": {"../other": "x"}}))
    with pytest.raises(ValueError, match="invalid study input"):
        archive.verify_files(root, manifest)


def test_cache_is_data_only_and_corruption_cannot_change_features(tmp_path: Path):
    p = _panel()
    payload = archive._to_cache(p.links, p.industry, p.filings, {"primary": {}})
    path = tmp_path / "cache.json"
    expected = hashlib.sha256(payload).hexdigest()
    assert archive._read_cache(path, expected) is None
    path.write_bytes(payload)
    assert archive._read_cache(path, expected) == payload
    links, sectors, filings, _ = archive._from_cache(payload)
    assert (links, sectors, filings) == (p.links, p.industry, p.filings)
    replacements = deepcopy(p.filings)
    replacements[320193][0]["income"] = 100.0
    path.write_bytes(archive._to_cache(p.links, p.industry, replacements, {}))
    assert archive._read_cache(path, expected) is None


def test_map_conflict_and_unobserved_release(tmp_path: Path):
    folder = tmp_path / "wikicik"
    folder.mkdir()
    rows = [
        ["2024-02-01", "AAA", "000123", "S1"],
        ["2024-02-01", "AAA", "222", "S1"],
        ["2024-02-01", "BBB", "456", "S2"],
        ["2024-02-01", "BBB", "456", "S3"],
        ["2024-02-01", "CCC", "0", "S1"],
        ["2024-02-02", "AAA", None, "S1"],
    ]
    df = pd.DataFrame(rows, columns=pd.Index(["date", "Symbol", "CIK", "GICS Sector"]))
    df["date"] = pd.to_datetime(df["date"]).dt.date
    df.to_parquet(folder / "data.parquet")
    ids, sectors, audit = archive.read_links(tmp_path, ["wikicik/data.parquet"])
    assert ids == {date(2024, 2, 1): {"BBB": 456}}
    assert sectors == {date(2024, 2, 1): {}}
    assert audit == {
        "conflicts": {"2024-02-01/AAA": [123, 222]},
        "empty_dates": {"2024-02-02": 1},
        "invalid_rows": 1,
    }
