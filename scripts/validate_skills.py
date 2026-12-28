"""Validate Skill references against the concrete tool registrations in every catalog."""

import json
import re
import tempfile
from pathlib import Path

from alphamosaic.core.service import ApplicationService
from alphamosaic.mcp.server import Profile, create_server

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins" / "alphamosaic"
AUDIT = {"verify_study", "compare_studies", "archive_registry", "forward_calendar"}
PLANS = {
    "research_datasets", "research_experiments", "plan_research", "run_research_plan",
    "reconcile_research_plan", "research_plan_status", "research_plan_report",
    "run_research_experiment", "compare_research_experiments",
}
SKILLS = {
    "market-scan": {"run_study", "get_study_report", "provider_health", "framework_matrix",
                    "scan_market", "rank_opportunities", "research_portfolio", "job_status"},
    "stock-analysis": {"provider_health", "analyze_stock", "compare_stocks", "research_portfolio",
                       "job_status"},
    "portfolio-research": {"provider_health", "framework_matrix", "research_portfolio",
                           "job_status", "cancel_queued_job"},
    "strategy-evaluation": {"framework_matrix", "run_backtest", "evaluate_strategy",
                            "get_signal_history", "get_forward_performance"},
    "multi-agent-research": {"agent_capabilities", "submit_agent_research", "agent_task_status",
                             "agent_task_result", "cancel_agent_task"},
    "evidence-audit": AUDIT,
    "experiment-plan": PLANS | {"job_status", "cancel_queued_job"},
}
NATIVE = {
    "alphamosaic": {"research_start", "research_status", "research_evidence",
                    "research_scenario", "research_recall", "cancel_queued_job"},
    "alphamosaic-risk": {"verify_study", "research_evidence", "research_status", "research_recall"},
    "alphamosaic-archive": {"archive_registry", "verify_study", "research_scenario",
                            "research_evidence", "research_status", "cancel_queued_job"},
    "alphamosaic-review": {"research_recall", "research_note", "verify_study", "compare_studies"},
    "alphamosaic-forward": {"forward_calendar", "get_signal_history", "get_forward_performance",
                            "evaluate_forward"},
    "alphamosaic-lab": PLANS | {"research_strategies", "research_plans", "lab_job_status",
                                "cancel_lab_job", "register_study_dataset", "verify_study"},
}


def catalogs() -> dict[Profile, set[str]]:
    sizes: dict[Profile, int] = {"agent": 10, "evidence": 4, "lab": 14, "full": 39}
    found: dict[Profile, set[str]] = {}
    with tempfile.TemporaryDirectory() as directory:
        service = ApplicationService(Path(directory))
        for profile, count in sizes.items():
            tools = create_server(service, profile=profile)._tool_manager.list_tools()
            names = {tool.name for tool in tools}
            if len(names) != len(tools) or len(names) != count:
                raise ValueError(f"Unexpected tool list for {profile}")
            found[profile] = names
    if len(found["agent"] | found["evidence"] | found["lab"]) != 28:
        raise ValueError("Native server names overlap")
    if found["full"] & found["evidence"]:
        raise ValueError("Portable server names overlap")
    return found


def check(root: Path, specs: dict[str, set[str]], available: set[str], known: set[str]) -> None:
    if {p.parent.name for p in root.glob("*/SKILL.md")} != set(specs):
        raise ValueError(f"Unexpected Skills in {root}")
    for name, required in specs.items():
        folder = root / name
        content = (folder / "SKILL.md").read_text("utf-8")
        header = re.match(r"\A---\s*\n(.*?)\n---", content, re.DOTALL)
        if not header or f"name: {name}" not in header[1].splitlines() or "description: " not in header[1]:
            raise ValueError(f"{name} needs name and description")
        refs = set(re.findall(r"`([a-z][a-z_]+)(?:\(|`)", content))
        if missing := required - (refs & available):
            raise ValueError(f"{name} lacks required tools: {sorted(missing)}")
        if wrong := (refs & known) - available:
            raise ValueError(f"{name} references another interface: {sorted(wrong)}")
        if name in NATIVE:
            interface = (folder / "agents/openai.yaml").read_text("utf-8")
            if f"${name} " not in interface:
                raise ValueError(f"Missing explicit prompt for {name}")
        elif name not in {"strategy-evaluation", "evidence-audit"}:
            if "15 minutes" not in content or (name != "multi-agent-research" and "READY" not in content):
                raise ValueError(f"{name} needs bounded polling and terminal states")


def main() -> int:
    tools = catalogs()
    native = tools["agent"] | tools["evidence"] | tools["lab"]
    portable = tools["full"] | tools["evidence"]
    check(ROOT / "skills", NATIVE, native, native | portable)
    check(PLUGIN / "skills", SKILLS, portable, native | portable)
    print(json.dumps({"status": "READY", "native_skills": sorted(NATIVE),
                      "portable_skills": sorted(SKILLS), "chatgpt_remote": "NOT_VERIFIED",
                      "tool_counts": {k: len(v) for k, v in tools.items()}}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
