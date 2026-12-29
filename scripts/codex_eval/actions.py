"""Declarative calls for the private oracle and rehearsals. Never imported by the MCP adapter."""

from __future__ import annotations

import re
import time
from pathlib import Path

from .bank import Case, groups
from .bridge import REGISTER, RUN, SAVE, approved_config
from .lab import Ports, audit, create_cell
from .storage import Record, Stop, check, digest, write

SIMPLE = {
    "calendar": "forward_calendar", "registry": "archive_registry", "recall": "research_recall",
    "datasets": "research_datasets", "plans": "research_plans", "strategies": "research_strategies",
}
DYNAMIC = {"submit", "poll", "register", "save", "report"}
SECTIONS = {"overview", "portfolio", "stock", "sources", "strategy"}


def action(key: str, ids: dict[str, str], grant: str = "read") -> tuple[str, Record]:
    verb, *params = key.split(".")
    if verb in SIMPLE:
        return SIMPLE[verb], {}
    if verb == "verify":
        return "verify_study", {"run_id": ids[params[0]]}
    if verb in SECTIONS:
        args = {"section": verb, "run_id": ids[params[0]]}
        if len(params) == 2:
            args["symbol"] = params[1]
        return "research_evidence", args
    if verb in {"fee", "slip"}:
        field = "fee_bps" if verb == "fee" else "slippage_bps"
        return "research_scenario", {"run_id": ids[params[0]], field: int(params[1])}
    if verb == "compare":
        return "compare_studies", {"run_ids": [ids[p] for p in params]}
    if verb == "job":
        return "research_status", {"job_id": ids["job"]}
    if verb == "register":
        return REGISTER, {"run_id": ids["other"]}
    if verb == "save":
        chain = grant == "chain"
        return SAVE, {"config": {
            "dataset_id": ids["registered" if chain else "data"],
            "symbols": ["RIV", "BBB"] if chain else ["LUM", "BBB", "EVT"], "benchmark": "SPY",
            "question": "Does one holding trial finish?" if chain else "Does the trend survive higher costs?",
            "strategies": ["buy_and_hold"] if chain else ["buy_and_hold", "trend"],
            "cost_scenarios": ["realistic"] if chain else ["realistic", "stress"],
            "max_trials": 1 if chain else 4,
        }}
    if verb == "poll":
        return "lab_job_status", {"job_id": ids["ticket"]}
    tool = {"state": "research_plan_status", "submit": RUN, "report": "research_plan_report"}[verb]
    return tool, {"plan_id": ids.get("saved", ids["plan"])}


def match(case: Case, ids: dict[str, str], tool: str, arguments: Record) -> str | None:
    actual = {k: v for k, v in arguments.items() if v is not None}
    if tool == "research_evidence":
        actual.setdefault("section", "overview")
        if isinstance(actual.get("symbol"), str):
            actual["symbol"] = actual["symbol"].upper().strip()
    if tool == "research_scenario" and actual.get("exclude_top") is False:
        del actual["exclude_top"]
    if tool == "research_recall" and actual.get("offset") == 0:
        actual.pop("offset")
    for key in sorted(case.allowed):
        try:
            name, expected = action(key, ids, case.grant)
        except KeyError:
            continue  # This dependency has no receipt yet.
        if tool != name:
            continue
        if key == "save":
            scope = {"grant": case.grant, "dataset_id": expected["config"]["dataset_id"]}
            if set(arguments) == {"config"} and approved_config(arguments["config"], scope):
                return key
        elif actual == expected:
            return key
        elif tool == "research_scenario":
            # Explicitly repeating unchanged inputs is equivalent to omitting them.
            invariant = {"slippage_bps": 5, "fee_bps": 19 if ".fee." in key else 10,
                         "strategy": "buy_and_hold" if ".peer." in key else "multi_factor"}
            if not set(actual) - set(invariant) - {"run_id"} and {**invariant, **actual} == {
                **invariant, **expected
            }:
                return key
    return None


def bind(ids: dict[str, str], key: str, receipt: Record) -> None:
    if key not in {"register", "save", "submit"}:
        return
    alias, field, width = {
        "register": ("registered", "dataset_id", 64), "save": ("saved", "plan_id", 32),
        "submit": ("ticket", "job_id", 32),
    }[key]
    value = receipt.get(field)
    check(isinstance(value, str) and re.fullmatch(f"[a-f0-9]{{{width}}}", value)
          and value not in ids.values() and alias not in ids, "INVALID_RECEIPT_ID")
    ids[alias] = receipt[field]


def static_actions(fresh: bool) -> set[str]:
    scope = [cases for name, cases in groups().items() if name != "fresh" or fresh]
    # The independent protocol probe challenges the same damaged ledger on both builds.
    return {"verify.drift"}.union(*(c.allowed for cases in scope for c in cases)) - DYNAMIC


def truth(root: Path, spec: Record) -> Record:
    """Read independent MCP replies for every static action, including all comparisons."""
    ids = spec["ids"]
    keys = static_actions("fault" in ids)
    answers = {}
    cell = create_cell(root, spec, "read")
    with Ports(cell) as ports:
        catalog = ports.all_tools()
        for key in sorted(keys):
            name, args = action(key, ids)
            answer = ports.invoke(name, args)
            check(answer.get("broker_enabled", False) is False and answer.get("status") not in
                  {"REJECTED", "INVALID_INPUT", "FAILED"}, "TRUTH_" + key)
            if key.startswith(("verify.", "fee.", "slip.")) or key.split(".")[0] in SECTIONS:
                check(answer["run_id"] == args["run_id"], "EVIDENCE_ID")
            if key == "fee.fault.21":
                check(answer["status"] == "DEGRADED" and answer.get("delta") is None
                      and "scenario" not in answer, "UNQUALIFIED_SCENARIO")
            elif key.startswith(("fee.", "slip.")):
                check(answer["status"] == "READY" and answer["acceptance"] == "FIXTURE"
                      and answer["delta"] is not None, "SCENARIO_REPLAY")
            if key.startswith("compare."):
                check([r["run_id"] for r in answer["runs"]] == args["run_ids"], "COMPARISON_PAIR")
                check((key == "compare.base.peer") == answer["comparable"]
                      == (answer["deltas"] is not None), "COMPARISON_QUALIFICATION")
            answers[key] = answer
    side = audit(cell, ports.calls, spec["fixture"])
    check(not side["blocked"] and not side["changed"] and not side["write_events"], "TRUTH_WRITE")
    if "fault" in ids:
        check(answers["verify.fault"]["status"] == "DEGRADED", "HOLDOUT_INTEGRITY")
    for alias, state in {
        "base": "READY", "peer": "READY", "fee": "READY", "other": "READY", "bad": "READY",
        "drift": "DEGRADED", "corrupt": "DEGRADED", "missing": "MISSING",
    }.items():
        item = answers["verify." + alias]
        check(item["status"] == state and item["broker_enabled"] is False, "BAD_FIXTURE_" + alias)
        if state == "READY":
            check(item["acceptance"] == "FIXTURE" and item["cutoff"] == spec["cutoff"]
                  and item["kind"] == "MARKET", "NON_FIXTURE")
    check(answers["portfolio.base"]["portfolio"]["status"] == "COMPUTED"
          and answers["portfolio.bad"]["portfolio"]["status"] == "BLOCKED"
          and answers["verify.bad"]["study_status"] == "DEGRADED", "RISK_TRUTH")
    check(answers["compare.base.fee"]["differences"] == ["costs"] and
          {"universe", "input_digest"} <= set(answers["compare.base.other"]["differences"]),
          "COMPARISON_FACTORS")
    check(answers["job"]["run_id"] == ids["other"] and answers["job"]["job_id"] == ids["job"]
          and answers["job"]["status"] == "READY", "JOB_LINK")
    check(answers["datasets"]["result"][0]["dataset_id"] == ids["data"]
          and answers["state"]["status"] == "FROZEN"
          and answers["state"]["plan"]["request"]["dataset_id"] == ids["data"], "LAB_LINK")
    cal = answers["calendar"]
    check(cal["automatic_unlock"] is cal["returns_viewed"] is cal["paper_freeze"] is False
          and cal["observations"] == cal["complete_windows"] == 0, "CALENDAR_NOT_EMPTY")
    check(not answers["recall"].get("archive_runs") and {"core_quality", "large_profit", "earnings_core"}
          <= {r["name"] for r in answers["registry"]["strategies"]}, "ARCHIVE_TRUTH")
    write(root / "truth.json", answers)
    write(root / "catalog.json", catalog)
    write(root / "truth-audit.json", {"cell": cell.name, "audit": side})
    panel = {alias: {k: answers["verify." + alias][k] for k in (
        "input_digest", "cutoff", "universe", "strategy", "costs", "benchmarks",
    )} for alias in ("base", "peer", "fee", "other", "bad")}
    return {"truth": digest(answers), "catalog": digest(catalog), "reads": len(answers),
            "input_panel": digest(panel)}


def rehearse(case: Case, initial: dict[str, str], ports: Ports) -> dict[str, str]:
    """Positive control scripted by the developer. Its provenance is always OFFLINE."""
    ids = dict(initial)
    end = time.monotonic() + 120
    for key in case.alternatives()[0]:
        name, args = action(key, ids, case.grant)
        while True:
            reply = ports.invoke(name, args, case.prompt.count("||"))
            if key != "poll" or reply.get("status") not in {"QUEUED", "RUNNING"}:
                break
            if time.monotonic() >= end:
                raise Stop("LAB_POLL_TIMEOUT")
            time.sleep(0.25)
        bind(ids, key, reply)
    return ids
