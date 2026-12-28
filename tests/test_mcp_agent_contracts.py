"""Agent-facing tool registry, annotations, schemas, and Skill contracts."""

import re
from pathlib import Path

from alphamosaic.mcp.server import create_server

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_TOOLS = {
    "system_status",
    "provider_health",
    "framework_matrix",
    "agent_capabilities",
    "submit_agent_research",
    "agent_task_status",
    "agent_task_result",
    "cancel_agent_task",
    "research_datasets",
    "research_experiments",
    "plan_research",
    "run_research_plan",
    "reconcile_research_plan",
    "research_plan_status",
    "research_plan_report",
    "cancel_queued_job",
    "run_research_experiment",
    "compare_research_experiments",
    "scan_market",
    "run_study",
    "get_study_report",
    "discover_opportunities",
    "rank_opportunities",
    "analyze_stock",
    "compare_stocks",
    "research_portfolio",
    "job_status",
    "evaluate_strategy",
    "run_backtest",
    "get_signal_history",
    "get_forward_performance",
    "evaluate_forward",
    "generate_investment_report",
    "get_system_status",
    "list_providers",
    "scan_opportunities",
    "get_stock_snapshot",
    "get_candidate_ranking",
    "get_research_report",
}


def test_all_registered_tools_have_descriptions_and_behavioral_annotations() -> None:
    tools = {tool.name: tool for tool in create_server()._tool_manager.list_tools()}
    assert set(tools) == EXPECTED_TOOLS
    assert all(tool.description.strip() for tool in tools.values())
    assert all(
        tool.annotations is not None and tool.annotations.destructive_hint is False
        for tool in tools.values()
    )

    local_reads = {
        "system_status",
        "provider_health",
        "framework_matrix",
        "agent_capabilities",
        "agent_task_status",
        "agent_task_result",
        "research_datasets",
        "research_experiments",
        "research_plan_status",
        "research_plan_report",
        "compare_research_experiments",
        "rank_opportunities",
        "job_status",
        "get_signal_history",
        "get_forward_performance",
        "get_system_status",
        "list_providers",
        "get_candidate_ranking",
        "get_research_report",
        "get_study_report",
    }
    local_writes = {
        "plan_research",
        "reconcile_research_plan",
        "cancel_queued_job",
        "run_research_experiment",
    }
    external_reads = {
        "analyze_stock",
        "compare_stocks",
        "evaluate_strategy",
        "run_backtest",
        "generate_investment_report",
        "get_stock_snapshot",
    }
    external_writes = {
        "run_research_plan",
        "scan_market",
        "run_study",
        "discover_opportunities",
        "research_portfolio",
        "evaluate_forward",
        "scan_opportunities",
        "submit_agent_research",
        "cancel_agent_task",
    }
    for name in local_reads:
        annotation = tools[name].annotations
        assert annotation is not None
        assert annotation.read_only_hint and annotation.idempotent_hint
        assert not annotation.open_world_hint
    for name in local_writes:
        annotation = tools[name].annotations
        assert annotation is not None
        assert not annotation.read_only_hint and not annotation.idempotent_hint
        assert not annotation.open_world_hint
    for name in external_reads:
        annotation = tools[name].annotations
        assert annotation is not None
        assert annotation.read_only_hint and annotation.idempotent_hint
        assert annotation.open_world_hint
    for name in external_writes:
        annotation = tools[name].annotations
        assert annotation is not None
        assert not annotation.read_only_hint and not annotation.idempotent_hint
        assert annotation.open_world_hint
    assert local_reads | local_writes | external_reads | external_writes == EXPECTED_TOOLS


def test_input_schemas_reject_unknown_configuration_and_backtest_parameters() -> None:
    tools = {tool.name: tool for tool in create_server()._tool_manager.list_tools()}
    for tool_name, model_name in (
        ("plan_research", "ResearchPlanRequest"),
        ("run_research_experiment", "ExperimentConfig"),
    ):
        schema = tools[tool_name].parameters
        assert schema["properties"]["config"]["$ref"] == f"#/$defs/{model_name}"
        assert schema["$defs"][model_name]["additionalProperties"] is False
    assert set(tools["run_backtest"].parameters["properties"]) == {
        "symbol",
        "strategy",
        "out_of_sample",
        "fee_bps",
        "slippage_bps",
        "compare_analytics",
    }
    assert "run_id" in tools["rank_opportunities"].parameters["properties"]
    assert "run_id" in tools["get_candidate_ranking"].parameters["properties"]


def test_skill_names_tools_and_polling_contract_match_server() -> None:
    tools = EXPECTED_TOOLS
    skill_root = ROOT / "plugins" / "alphamosaic" / "skills"
    for directory in ("market-scan", "stock-analysis", "portfolio-research", "strategy-evaluation", "multi-agent-research"):
        content = (skill_root / directory / "SKILL.md").read_text(encoding="utf-8")
        match = re.search(r"\A---\s*\n(.*?)\n---", content, re.DOTALL)
        assert match
        name = re.search(r"(?m)^name:\s*([a-z0-9-]+)\s*$", match.group(1))
        assert name and name.group(1) == directory
        referenced = set(re.findall(r"`([a-z][a-z0-9_]*)`", content))
        assert referenced <= tools | {
            "compare_analytics",
            "cutoff",
            "fee_bps",
            "slippage_bps",
            "job_id",
            "out_of_sample",
            "result",
            "run_id",
            "strategy",
            "symbol",
        }
        if directory != "strategy-evaluation":
            assert "15 minutes" in content
            if directory != "multi-agent-research":
                assert "READY" in content and "DEGRADED" in content
    strategy = (skill_root / "strategy-evaluation" / "SKILL.md").read_text(encoding="utf-8")
    assert "compare_analytics" in strategy
    assert "`slippage_bps`" in strategy and "has no period" in strategy
    assert "benchmark, slippage, or rebalance" not in strategy
