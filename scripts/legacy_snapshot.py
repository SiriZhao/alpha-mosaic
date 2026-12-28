"""Reconstruct the v0.6.0 three-name comparison from the verified v0.5.0 study.

This helper is for an isolated run. The input report and SEC archive are read-only.
The output is a derivative with new identities and a distinct SEC acquisition time.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from alphamosaic.core.contracts import AnnualFiling, CompanyFundamentals, DataQuality
from alphamosaic.core.service import ApplicationService
from alphamosaic.reporting.store import ReportStore
from scripts.selection_data import DOW_CIK, INPUTS, filing_rows, read_sec, verify_files

ORIGINAL = "c41cc3b8b030ccaa36e9968c11c3e0630bc5cfb277dfe1e4a5a557efd541f4b6"


def derive(report: Path, source: Path, home: Path) -> str:
    old = ReportStore(report.parent)
    run = report.name
    study = old.study(run)
    original = old.get(run)
    if original is None or study.get("status") != "COMPLETED":
        raise ValueError("complete original study required")
    origin_digest = hashlib.sha256((report / "report.json").read_bytes()).hexdigest()
    if origin_digest != ORIGINAL or original.run_id != run:
        raise ValueError("expected the original archived v0.5.0 report")
    if home.resolve().is_relative_to(report.resolve()) or home.resolve().is_relative_to(
        source.resolve()
    ):
        raise ValueError("choose a separate working directory")
    home.mkdir(parents=True, exist_ok=False)
    manifest = verify_files(source)
    extra = verify_files(source / "additional", INPUTS.with_name("selection_additional.json"))
    a, b = read_sec(
        source, [key for key in manifest["sha256"] if "2023q1" <= key.rsplit("/", 1)[-1]]
    )
    c, d = read_sec(source / "additional", list(extra["sha256"]))
    ids = {s: DOW_CIK[s] for s in original.universe_symbols}
    fetched = datetime.fromisoformat(extra["retrieved_at"])
    cutoff = max(original.cutoff, fetched)
    primary_fetched = datetime.fromisoformat(manifest["retrieved_at"])
    facts = filing_rows(a, b, set(ids.values()), primary_fetched)
    for cik, group in filing_rows(c, d, set(ids.values()), fetched).items():
        facts.setdefault(cik, []).extend(group)
    batches = dict(original.source_batches)
    counts = {}
    for s, cik in ids.items():
        visible = [AnnualFiling(symbol=s, **r) for r in facts.get(cik, [])]
        visible = [f for f in visible if f.known_at <= original.cutoff]
        counts[s] = len(visible)
        if not visible:
            raise ValueError(f"no eligible 10-K for {s}")
        known = max(f.known_at for f in visible)
        fundamentals = CompanyFundamentals(
            symbol=s,
            source="SEC_FSDS",
            source_url=manifest["sources"]["sec"],
            known_at=known,
            observed_at=known,
            as_of=cutoff,
            currency="USD",
            data_quality=DataQuality.HISTORICAL,
            adjustment_policy="NOT_APPLICABLE",
            provenance={"cik": str(cik), "archive_joined_at": fetched.isoformat()},
            license_scope="LOCAL_RESEARCH_ONLY",
            pit_status="RECONSTRUCTED",
            annual_filings=visible,
        )
        batches[s] = {**batches[s], "fundamentals": fundamentals.model_dump(mode="json")}
    derived_id = uuid4().hex
    scan = original.model_copy(
        update={
            "run_id": derived_id,
            "created_at": datetime.now(UTC),
            "source_batches": batches,
            "cutoff": cutoff,
        }
    )
    ledger = json.loads((report / "replay.json").read_text("utf8"))
    derivative = {
        **study,
        "cutoff": cutoff.isoformat(),
        "run_id": derived_id,
        "frozen_signal_ids": [],
        "freeze_requested": False,
        "reconstruction": {
            "price_cutoff": original.cutoff.isoformat(),
            "price_report_sha256": origin_digest,
            "origin": run,
            "filings": counts,
            "sec_primary_retrieved_at": primary_fetched.isoformat(),
            "sec_archive_joined_at": fetched.isoformat(),
            "status": "HISTORICAL_RECONSTRUCTED",
            "baseline": "original historical ledger",
        },
    }
    service = ApplicationService(home=home)
    service.store.save(scan, study=derivative, ledger=ledger)
    if service.study_report(derived_id)["reconstruction"] != derivative["reconstruction"]:
        raise ValueError("derivative checksum or metadata failed")
    old.study(run)
    print(json.dumps(derivative["reconstruction"]))
    return derived_id


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("new_home", type=Path)
    args = parser.parse_args()
    print(derive(args.report, args.source, args.new_home))
