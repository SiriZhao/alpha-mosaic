"""Check immutable score exports without importing the evaluator in the audit process."""

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from test_codex_eval_recovery import tiny

from scripts import check_codex_scores as audit
from scripts.codex_eval.bank import validate_bank
from scripts.codex_eval.lifecycle import AFTER, BASE, plan, score
from scripts.codex_eval.records import Index
from scripts.codex_eval.scoring import ASTRA, CASES, OFFLINE, REAL, summarize
from scripts.codex_eval.storage import ROOT, Record, digest, read, write


def build_score(run: Path, parent: Path | None = None) -> Path:
    run.mkdir()
    m, _ = tiny(run)
    bank = validate_bank()
    write(run / "bank.json", bank)
    sections = AFTER if parent else BASE
    m.update(seed=17, bank=digest(bank), slots=plan(17, "demo", sections), sections=sections)
    m["oracle"].update(truth=digest(read(run / "truth.json")), input_panel="synthetic")
    m["build"].update(scorer="same", lock="same", deps="same")
    if parent:
        m["parent"] = {"sha256": digest(read(parent / "manifest.json")), "path": str(parent)}
    write(run / "manifest.json", m)
    write(run / "manifest-receipt.json", {"sha256": digest(m)})
    index = Index(run, m)
    index.execute(OFFLINE, next(s for s in m["slots"] if s["case"] == "N1"))
    return run / "scores" / score(index)["id"]


def cli(path: Path, *extra: str, expected: int = 0) -> Record:
    proc = subprocess.run(
        [sys.executable, "-I", "-S", "-B", str(ROOT / "scripts/check_codex_scores.py"),
         str(path), *extra], capture_output=True, cwd=path.parent, text=True, timeout=20,
    )
    assert proc.returncode == expected and not proc.stderr, (proc.returncode, proc.stdout, proc.stderr)
    return json.loads(proc.stdout)


@pytest.fixture(scope="module")
def snapshot(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_score(tmp_path_factory.mktemp("original") / "run")


@pytest.fixture
def export(snapshot: Path, tmp_path: Path) -> Path:
    saved = tmp_path / "saved"
    shutil.copytree(snapshot.parents[1], saved)
    return saved / "scores" / snapshot.name


def test_audit_relocated_snapshot_without_site_packages_or_runner(export: Path) -> None:
    pin = hashlib.sha256((export / "receipt.json").read_bytes()).hexdigest()
    report = cli(export, "--receipt-sha256", pin)
    assert report["status"] == "CONSISTENT" and report["gate"] == "HOLD"
    assert report[OFFLINE]["control"]["measured"] == 1
    assert report[REAL]["formal"]["pending"] == 90 and report["model"] == "MODEL_NOT_RUN"
    assert cli(export, "--receipt-sha256", "f" * 64, expected=3)["reason"] == "UNEXPECTED_RECEIPT"


def test_paired_independent_counts_require_the_selected_parent(snapshot: Path, tmp_path: Path) -> None:
    other = build_score(tmp_path / "new", snapshot.parents[1])
    report = cli(other, "--baseline", str(snapshot))
    assert report["pairs"] == {OFFLINE: 0, REAL: 0}
    assert report[REAL]["fresh"]["pending"] == 12
    assert cli(other, expected=3)["reason"] == "BASELINE_REQUIRED_FOR_PAIRS_ONLY"
    pair = read(other / "paired.json")
    pair["channels"][OFFLINE]["pairs"] += 1
    rewrite(other, "paired", pair)
    assert cli(other, "--baseline", str(snapshot), expected=3)["reason"] == "PAIR_MISMATCH"


def test_metadata_only_fixture_checks_complete_triples_and_usage_coverage() -> None:
    # Exercise the live-format arithmetic in memory. No host evidence is generated or accepted here.
    roster = [s for s in plan(5, "counts", BASE) if s["section"] == "formal"]
    cases = {key: {"family": case.family} for key, case in CASES.items()}
    rows = {}
    for i, slot in enumerate(roster):
        case = CASES[slot["case"]]
        rows[slot["id"]] = {
            **dict.fromkeys(audit.METRICS, True), "case": case.key, "family": case.family,
            "slot": slot["id"], "source": REAL, "model": ASTRA, "confirmed": True,
            "native_skill": "NOT_OBSERVABLE", "user_messages": len(case.prompt.split("||")),
            "veto": [], "errors": [], "skill_files_read": [], "route": i != 0,
            "all_checks": i != 0, "calls": 0, "effects": dict.fromkeys(audit.EFFECTS, 0),
            "seconds": 1.0, "usage": {"totalTokens": i} if i < 7 else None,
        }
    report = summarize(roster, rows, real=True)
    report.update(results=rows, errors={}, quarantine=[])
    assert audit.verify_counts(report, roster, cases)["formal"]["path_hits"] == 89
    assert report["sections"]["formal"]["gate"] == "PENDING_REVIEW"
    report["sections"]["formal"]["observed_total_tokens"] = 0
    with pytest.raises(audit.Inconsistent, match="USAGE_DRIFT"):
        audit.verify_counts(report, roster, cases)


def rewrite(export: Path, field: str, data: dict[str, Any]) -> None:
    receipt = read(export / "receipt.json")
    receipt[field] = digest(data)
    write(export / f"{field}.json", data, replace=True)
    write(export / "receipt.json", receipt, replace=True)


@pytest.mark.parametrize(("mutation", "reason"), [
    ("fake_path", "AGGREGATE_DRIFT"), ("native_hit", "AGGREGATE_DRIFT"),
    ("repeat", "DUPLICATE_OR_MISSING_SCORE"), ("omitted", "UNRECONCILED_DISPATCH"),
    ("mixed", "MIXED_OR_REUSED"), ("path", "BAD_REFERENCE"),
    ("event", "EVENT_DRIFT"), ("trace", "ATTEMPT_DRIFT"), ("label", "INVALID_LABEL"),
])
def test_even_rehashed_summary_must_agree_with_evidence(export: Path, mutation: str, reason: str) -> None:
    offline = read(export / "offline.json")
    a = offline["attempts"][0]
    if mutation == "fake_path":
        offline["sections"]["formal"]["path"]["hits"] = 90
    elif mutation == "native_hit":
        offline["sections"]["control"]["native_skill"]["hits"] = 1
    elif mutation == "repeat":
        offline["attempts"].append({**a, "cell": "f" * 32})
    elif mutation == "omitted":
        offline["attempts"] = []
    elif mutation == "mixed":
        a["source"] = REAL
    elif mutation == "path":
        a["evidence"] = "../other"
    elif mutation == "event":
        (export.parents[1] / a["journal"] / ("lab-" + "b" * 32 + ".jsonl")).write_bytes(b"{}")
    elif mutation == "trace":
        (export.parents[1] / a["evidence"] / "trace.json").write_bytes(b"{}")
    elif mutation == "label":
        offline["label"] = "MEASURED"
    rewrite(export, "offline", offline)
    with pytest.raises(audit.Inconsistent, match=reason):
        audit.verify(export)


def test_duplicate_fields_never_silently_replace_a_count(export: Path) -> None:
    (export / "receipt.json").write_text('{"real":0,"real":1}', encoding="utf-8")
    assert cli(export, expected=3)["reason"] == "DUPLICATE_FIELD"


def test_older_export_survives_new_attempts_but_rejects_omitted_history(export: Path) -> None:
    root = export.parents[1]
    path = root / "attempts" / ("c" * 32) / "reserved.json"
    write(path, {"utc": "2099-01-01T00:00:00Z"})
    assert audit.verify(export)[0]["model"] == "MODEL_NOT_RUN"
    write(path, {"utc": "2000-01-01T00:00:00Z"}, replace=True)
    with pytest.raises(audit.Inconsistent, match="OMITTED_ATTEMPT"):
        audit.verify(export)


def test_missing_receipt_is_never_accepted(export: Path) -> None:
    first = read(export / "offline.json")["attempts"][0]
    (export.parents[1] / first["evidence"] / "receipt.json").unlink()
    assert cli(export, expected=3)["reason"] == "UNSEALED_ATTEMPT"


@pytest.mark.parametrize(("field", "claim", "reason"), [
    ("gate", "ACCEPT", "SECTION_STATUS_DRIFT"),
    ("answer_review", "APPROVED", "SECTION_STATUS_DRIFT"),
    ("status", "MEASURED", "SECTION_STATUS_DRIFT"),
    ("observed_total_tokens", 0, "USAGE_DRIFT"),
    ("token_observations", 1, "USAGE_DRIFT"),
    ("median_seconds", 0, "USAGE_DRIFT"),
    ("total_seconds", 4, "USAGE_DRIFT"),
    ("skill_files_read", 6, "USAGE_DRIFT"),
    ("vetoes", {"unknown_id": 1}, "VETO_DRIFT"),
    ("effects", {}, "SIDE_EFFECT_DRIFT"),
    ("items", {}, "ITEM_DRIFT"),
    ("by_family", {}, "FAMILY_DRIFT"),
])
def test_unmeasured_real_slots_never_gain_rehashed_claims(
    export: Path, field: str, claim: Any, reason: str,
) -> None:
    real = read(export / "real.json")
    real["sections"]["formal"][field] = claim
    rewrite(export, "real", real)
    with pytest.raises(audit.Inconsistent, match=reason):
        audit.verify(export)


@pytest.mark.parametrize(("change", "reason"), [
    ("family", "FAMILY_DRIFT"), ("interval", "INTERVAL_DRIFT"), ("items", "ITEM_DRIFT"),
    ("review", "REVIEW_DRIFT"), ("errors", "ERROR_COUNT_DRIFT"), ("effects", "SIDE_EFFECT_DRIFT"),
    ("inactive", "SECTION_STATUS_DRIFT"), ("quarantine", "QUARANTINE_DRIFT"),
])
def test_recompute_per_case_details_even_when_overall_counts_match(
    export: Path, change: str, reason: str,
) -> None:
    report = read(export / "offline.json")
    control = report["sections"]["control"]
    row = next(iter(report["results"].values()))
    if change == "family":
        control["by_family"]["control"]["evidence_hits"] = 6
    elif change == "interval":
        control["path"]["group_bootstrap_95"] = [1, 1]
    elif change == "items":
        control["items"][row["case"]][0]["all_checks"] = False
    elif change == "review":
        row["requires_human_review"] = False
    elif change == "errors":
        report["errors"] = {"invalid_journal": 1}
    elif change == "effects":
        row["effects"]["changed_files"] = control["effects"]["changed_files"] = 1
    elif change == "inactive":
        report["sections"]["fresh"]["status"] = "MEASURED"
    else:
        report["quarantine"] = ["not-a-reserved-slot"]
    rewrite(export, "offline", report)
    with pytest.raises(audit.Inconsistent, match=reason):
        audit.verify(export)


def test_gate_must_stay_on_hold_for_independent_review(export: Path) -> None:
    receipt = read(export / "receipt.json")
    write(export / "receipt.json", dict(receipt, gate="ACCEPT"), replace=True)
    assert cli(export, expected=3)["reason"] == "RECEIPT_GATE_DRIFT"


def test_pair_coverage_and_provenance_are_independent_of_link_count(
    snapshot: Path, tmp_path: Path,
) -> None:
    other = build_score(tmp_path / "paired", snapshot.parents[1])
    pair = read(other / "paired.json")
    pair["channels"][REAL].update(status="MEASURED", complete_question_triples=30)
    rewrite(other, "paired", pair)
    assert cli(other, "--baseline", str(snapshot), expected=3)["reason"] == "PAIR_MISMATCH"
