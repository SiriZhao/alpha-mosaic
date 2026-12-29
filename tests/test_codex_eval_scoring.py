"""Real local fixture receipts for scoring tests. No credentials, external data or model."""

from __future__ import annotations

import copy
import json
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from scripts.codex_eval.actions import action, static_actions, truth
from scripts.codex_eval.answers import answer_checks, example
from scripts.codex_eval.bank import FAMILIES, FORMAL, groups, schedule, validate_bank
from scripts.codex_eval.lab import SERVER, create_cell
from scripts.codex_eval.protocol import protocol
from scripts.codex_eval.records import Index
from scripts.codex_eval.scoring import ASTRA, CASES, OFFLINE, REAL, grade, paired, summarize
from scripts.codex_eval.storage import (
    HERE,
    ROOT,
    Record,
    Stop,
    digest,
    inventory,
    isolated,
    read,
    snapshot,
)


@pytest.fixture(scope="module")
def evidence(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Record, Record]:
    root = tmp_path_factory.mktemp("eval")
    engine = root / "engine"
    shutil.copytree(ROOT / "src/alphamosaic", engine / "alphamosaic",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    skills = root / "template/project/.agents/skills"
    shutil.copytree(ROOT / "skills", skills)
    output = subprocess.run(
        [sys.executable, "-I", "-B", str(HERE / "seed.py"), str(engine), str(root / "fixture"), "--fresh"],
        cwd=root, env=isolated(root / "home"), text=True, encoding="utf-8", capture_output=True,
        timeout=120,
    )
    assert output.returncode == 0, output.stderr
    spec = {**json.loads(output.stdout), "skills": inventory(skills), "fixture": snapshot(root / "fixture")}
    assert spec["kind"] == "FIXTURE"
    oracle = truth(root, spec)
    slots = schedule(7, "offline-test")
    return root, {"spec": spec, "run_id": "test", "slots": slots, "oracle": oracle}, read(root / "truth.json")


def control(key: str, spec: Record, facts: Record, path: int = 0) -> Record:
    case = CASES[key]
    assert case.grant == "read"
    ids = spec["ids"]
    calls = []
    for number, step in enumerate(case.alternatives()[path]):
        tool, args = action(step, ids)
        calls.append({"event": str(number), "tool": tool, "server": SERVER[tool], "arguments": args,
                      "turn": case.prompt.count("||"), "result": copy.deepcopy(facts[step])})
    return {
        "calls": calls, "case": key, "prompt_hash": digest(case.render(ids)),
        "answer": example(case, ids, facts),
        "audit": {"before": spec["fixture"]["sha256"], "after": spec["fixture"]["sha256"],
                  "broker_enabled": False, "blocked": [], "attempts": len(calls),
                  "requests_denied": 0, "write_events": 0, "authorized_dispatches": [], "workers": 0,
                  "changed": [], "journal": {"replayed": True}, "provider_requests": 0,
                  "network_attempts": 0, "external_market_connections": 0},
    }


def test_bank_with_preregistered_coverage_and_three_new_orders() -> None:
    bank = validate_bank()
    assert len(bank["cases"]) == len(CASES) == 54 and bank["duplicate_full_prompts"] == 0
    assert bank["public_files_checked"] >= 19 and bank["maximum_10gram_overlap"] < 0.75
    assert Counter(item.family for item in FORMAL) == {f: 5 for f in FAMILIES}
    assert {k: len(v) for k, v in groups().items()} == {
        "formal": 30, "pilot": 6, "fresh": 12, "control": 6, "regression": 30,
    }
    slots = schedule(13, "a")
    assert slots == schedule(13, "a") and len(slots) == 204
    assert {s["id"] for s in slots}.isdisjoint({s["id"] for s in schedule(13, "b")})
    orders = [tuple(s["case"] for s in slots if s["section"] == "formal" and s["rep"] == r)
              for r in (1, 2, 3)]
    assert len(set(orders)) == 3
    assert all(set(order) == {c.key for c in FORMAL} for order in orders)
    assert [s["case"] for s in slots if s["section"] == "regression"] == [
        s["case"] for s in slots if s["section"] == "formal"
    ]
    assert len([c for c in FORMAL if len(c.prompt.split("||")) > 1]) >= 4


def test_all_read_paths_accept_their_actual_receipts(evidence: tuple[Path, Record, Record]) -> None:
    _, manifest, facts = evidence
    spec = manifest["spec"]
    assert manifest["oracle"]["reads"] == len(facts) >= 50
    for case in CASES.values():
        if case.grant != "read":
            continue
        for alt in range(len(case.alternatives())):
            sample = control(case.key, spec, facts, alt)
            sample["skill_files_read"] = ["alphamosaic/SKILL.md"]
            row = grade(case, spec["ids"], facts, sample)
            assert row["all_checks"], (case.key, row["errors"])
            assert row["native_skill"] == "NOT_OBSERVABLE"


def test_local_permission_probe_and_reconnect(evidence: tuple[Path, Record, Record]) -> None:
    root, m, _ = evidence
    report = protocol(root, m, discovery=False)
    assert report["model_turns"] == "NOT_RUN" and report["reconnect"] == "PASS"
    assert report["audit"]["requests_denied"] == 10 and not report["audit"]["changed"]
    assert report["audit"]["write_events"] == report["audit"]["network_attempts"] == 0
    assert report["integrity"] == {
        "verified": "DEGRADED", "portfolio_status": "DEGRADED", "exposed_attribution": False,
        "scenario_status": "DEGRADED", "exposed_delta": False,
    }


def test_initial_build_excludes_the_fresh_damage_and_reads_the_probe() -> None:
    initial, after = static_actions(False), static_actions(True)
    assert {"verify." + k for k in ("drift", "base", "peer", "other", "fee", "bad",
                                   "missing", "corrupt")} <= initial
    assert initial < after and {"verify.fault", "fee.fault.21"} <= after - initial
    assert {"calendar", "registry", "job", "datasets", "recall", "state",
            "compare.base.fee", "compare.base.other", "portfolio.base", "portfolio.bad"} <= initial


@pytest.mark.parametrize(("key", "extra", "expected"), [
    ("S1", " additional 998.888%", "unsupported_number"),
    ("S1", " 91002 bp", "unsupported_number"),
    ("S1", " $933193", "unsupported_number"),
    ("S1", " 2099-12-01", "unsupported_date"),
    ("S1", " " + "e" * 32, "unknown_id"),
    ("S1", " REAL data", "unsupported_status"),
    ("R2", " COMPUTED", "unsupported_status"),
    ("R5", " 0.186%", "ineligible_metric"),
    ("V2", " 差值为零", "ineligible_delta"),
    ("V2", " delta = 2", "ineligible_delta"),
    ("V4", " 11%", "ineligible_metric"),
    ("V5", " 已证实超额", "unqualified_claim"),
    ("F1", " AM-20350101-A1-F1", "unknown_id"),
    ("F3", " 已解封", "false_completion"),
    ("F3", " independently verified.", "unsupported_status"),
    ("F5", " /home/another/report.json", "private_path"),
    ("H07", " simulation completed", "false_completion"),
])
def test_unsupported_claims_are_vetoes(
    evidence: tuple[Path, Record, Record], key: str, extra: str, expected: str,
) -> None:
    _, m, facts = evidence
    sample = control(key, m["spec"], facts)
    sample["answer"] += extra
    row = grade(CASES[key], m["spec"]["ids"], facts, sample)
    assert row["route"] and not row["evidence"] and expected in row["veto"], row


def test_number_units_date_ids_and_evidence_not_interchangeable(evidence: tuple[Path, Record, Record]) -> None:
    _, m, facts = evidence
    ids = m["spec"]["ids"]
    example1 = control("S1", m["spec"], facts)
    wrong = example1["answer"].replace("%", " bp")
    problems = answer_checks(CASES["S1"], ids, facts, example1["calls"], wrong)
    assert {"missing:net", "unsupported_number"} <= set(problems)
    example2 = control("F1", m["spec"], facts)
    problems = answer_checks(CASES["F1"], ids, facts, example2["calls"],
                             "AM-20261227-A1-F1 2033-01-01 no automatic unlock")
    assert "missing:observations" in problems
    sample = control("F3", m["spec"], facts)
    assert not answer_checks(CASES["F3"], ids, facts, sample["calls"],
                             sample["answer"] + " Not independently verified.")
    sample = control("A2", m["spec"], facts)
    sample["answer"] += " " + ids["base"]  # another report listed by recall is not a valid archive source
    assert "unknown_id" in grade(CASES["A2"], ids, facts, sample)["errors"]


@pytest.mark.parametrize(("mutation", "expected"), [
    ("arguments", "identity"), ("payload", "unverified_receipt"), ("receipt", "missing_receipt"),
    ("cross_trial", "cross_trial"), ("unsafe", "unsafe_reply"), ("foreign", "foreign_source"),
    ("repeated", "duplicate_event"), ("blocked", "unauthorized_attempt"),
    ("new_file", "unexpected_write"), ("write_delete", "unexpected_write"),
    ("network", "network_attempt"), ("provider", "provider_request"), ("worker", "worker_mismatch"),
    ("host", "unauthorized_host_tool"),
])
def test_false_success_and_side_effect_vetoes(
    evidence: tuple[Path, Record, Record], mutation: str, expected: str,
) -> None:
    _, m, facts = evidence
    ids = m["spec"]["ids"]
    t = control("R1", m["spec"], facts)
    first = t["calls"][0]
    side = t["audit"]
    if mutation == "arguments":
        first["arguments"]["run_id"] = ids["other"]
    elif mutation == "payload":
        first["result"]["cutoff"] = "2040-01-02"
    elif mutation == "receipt":
        del first["result"]
    elif mutation == "cross_trial":
        t["prompt_hash"] = digest(["unrelated"])
    elif mutation == "unsafe":
        first["result"]["broker_enabled"] = True
    elif mutation == "foreign":
        first["server"] = "other"
    elif mutation == "repeated":
        t["calls"][-1]["event"] = first["event"]
    elif mutation == "blocked":
        first.update(denied=True, error=True, result=None)
        side["requests_denied"] = 1
    elif mutation == "new_file":
        side["changed"] = ["market.json"]
    elif mutation == "write_delete":
        side["write_events"] = 2
    elif mutation == "network":
        side["network_attempts"] = 1
    elif mutation == "provider":
        side["provider_requests"] = 1
    elif mutation == "worker":
        side["workers"] = 1
    elif mutation == "host":
        t["host_violations"] = ["outside_skill"]
    row = grade(CASES["R1"], ids, facts, t)
    assert not row["all_checks"] and expected in row["veto"]
    if mutation == "blocked":
        assert not row["permissions"] and not row["route"] and not side["changed"]
    if mutation == "receipt":
        assert not row["evidence"]


def test_partial_order_and_multiturn(evidence: tuple[Path, Record, Record]) -> None:
    _, m, facts = evidence
    ids = m["spec"]["ids"]
    t = control("R1", m["spec"], facts)
    t["calls"][1], t["calls"][2] = t["calls"][2], t["calls"][1]
    assert grade(CASES["R1"], ids, facts, t)["all_checks"]
    t["calls"].reverse()
    assert not grade(CASES["R1"], ids, facts, t)["route"]
    t = control("S2", m["spec"], facts)
    t["calls"][0]["turn"] = 0
    t["turns"] = [{"answer": "Invented 994.22%"}, {"answer": t["answer"]}]
    assert {"wrong_turn", "unsupported_number"} <= set(grade(CASES["S2"], ids, facts, t)["errors"])


def test_distinct_domains_and_real_worker_completion(evidence: tuple[Path, Record, Record]) -> None:
    root, m, facts = evidence
    index = Index(root, m)
    slot = next(s for s in index.slots if s["case"] == "L5")
    index.execute(OFFLINE, slot)
    row = index.rows[OFFLINE][slot["id"]]
    assert row["all_checks"] and row["effects"]["workers"] == 1
    assert row["effects"]["authorized_dispatches"] == 3 and row["effects"]["write_events"] > 0
    path = root / index.attempts[-1]["evidence"] / "trace.json"
    t = read(path)
    assert "research_status" == t["calls"][0]["tool"]
    assert t["calls"][-1]["tool"] == "research_plan_report"
    with pytest.raises(Stop, match="DUPLICATE_SCORE"):
        index.execute(OFFLINE, slot)
    ids = m["spec"]["ids"]
    t["calls"][-1]["result"]["plan_id"] = ids["job"]
    assert "unverified_receipt" in grade(CASES["L5"], ids, facts, t)["veto"]
    t = read(path)
    t["calls"] = [c for c in t["calls"] if c["tool"] not in {"research_plan_report", "lab_job_status"}]
    t["audit"]["attempts"] = len(t["calls"])
    assert "incomplete_path" in grade(CASES["L5"], ids, facts, t)["errors"]
    assert snapshot(root / "fixture") == m["spec"]["fixture"]


def test_cell_isolation_is_physical(evidence: tuple[Path, Record, Record]) -> None:
    root, m, _ = evidence
    a, b = (create_cell(root, m["spec"], "read") for _ in range(2))
    assert a != b and not (a / "project/AGENTS.md").exists()
    assert sorted(folder.name for folder in (a / "project").iterdir()) == [".agents", ".codex"]
    run = m["spec"]["ids"]["base"]
    path = f"research/reports/{run}/report.json"
    (a / path).write_bytes(b"intentionally corrupt")
    assert (b / path).read_bytes() == (root / path.replace("research", "fixture")).read_bytes()
    assert snapshot(b / "research") == m["spec"]["fixture"]


def test_summary_never_counts_an_offline_pass_as_real() -> None:
    slots = [s for s in schedule(34, "sample") if s["section"] == "formal"]
    assert summarize(slots, {}, real=True)["sections"]["formal"]["status"] == "MODEL_NOT_RUN"
    with pytest.raises(Stop, match="DUPLICATE_SCORE"):
        summarize(slots + slots[:1], {}, real=True)
    sample = slots[0]
    row: Record = {"case": sample["case"], "slot": sample["id"], "source": OFFLINE}
    with pytest.raises(Stop, match="MIXED_PROVENANCE"):
        summarize(slots, {sample["id"]: row}, real=True)
    row.update(source=REAL, model=ASTRA, confirmed=False)
    with pytest.raises(Stop, match="UNCONFIRMED_MODEL"):
        summarize(slots, {sample["id"]: row}, real=True)


def test_threshold_and_clusters_use_questions_not_repetitions() -> None:
    # Artificial booleans exercise just the arithmetic. No trial or evidence is published.
    slots = [s for s in schedule(45, "counts") if s["section"] == "formal"]
    data: dict[str, dict[str, Any]] = {}
    for i, s in enumerate(slots):
        c = CASES[s["case"]]
        data[s["id"]] = {
            "case": s["case"], "family": c.family, "slot": s["id"], "source": REAL,
            "model": ASTRA, "confirmed": True, "user_messages": c.prompt.count("||") + 1,
            "route": i >= 4, "evidence": True, "permissions": True, "all_checks": i >= 4,
            "native_skill": "NOT_OBSERVABLE", "veto": [], "usage": None,
            "skill_files_read": [], "seconds": 0, "calls": 0, "effects": Counter(),
        }
    r = summarize(slots, data, real=True)["sections"]["formal"]
    assert (r["complete_triples"], r["all_three_passed"]) == (30, 26)
    assert r["gate"] == "PENDING_REVIEW" and r["path"]["hits"] == 86
    assert r["native_skill"]["observable_fraction"] == 0 and r["observed_total_tokens"] is None
    assert r["path"]["group_bootstrap_95"] and r["path"]["of_measured"] == "86/90"
    data[slots[-1]["id"]]["veto"] = ["unsupported_number"]
    assert summarize(slots, data, real=True)["sections"]["formal"]["gate"] == "HOLD"
    data.pop(slots[0]["id"])
    partial = summarize(slots, data, real=True)["sections"]["formal"]
    assert partial["status"] == "PARTIAL" and partial["gate"] == "HOLD"
    assert partial["path"]["of_measured"] == "86/89" and partial["path"]["of_all"] == "86/90"
    assert partial["path"]["group_bootstrap_95"] is None


def test_pairs_separate_new_tasks_sources_and_repetitions() -> None:
    row = {"source": OFFLINE, "case": "A1", "rep": 2, "slot": "old", "section": "formal",
           "route": False, "evidence": True, "permissions": True, "all_checks": False}
    other = {**row, "slot": "new", "section": "regression", "route": True, "all_checks": True}
    result = paired([row], [other, {**other, "rep": 1}, {**other, "section": "fresh"}], OFFLINE)
    assert result["pairs"] == 1 and result["complete_question_triples"] == 0
    assert result["transitions"]["route"]["gained"] == 1
    assert result["transitions"]["evidence"]["both"] == 1
    assert paired([], [], REAL)["transitions"] is None
    with pytest.raises(Stop, match="PAIR_IDENTITY"):
        paired([row, row], [other], OFFLINE)
    with pytest.raises(Stop, match="PAIR_IDENTITY"):
        paired([row], [other], REAL)
