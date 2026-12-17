"""Validate that bundled Skills reference tools exposed by the unified MCP server."""

import ast
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins" / "alphamosaic"
SERVER = ROOT / "src" / "alphamosaic" / "mcp" / "server.py"
SKILLS = {
    "market-scan": {"run_study", "get_study_report", "provider_health", "framework_matrix", "scan_market", "rank_opportunities", "research_portfolio", "job_status"},
    "stock-analysis": {"provider_health", "analyze_stock", "compare_stocks", "research_portfolio", "job_status"},
    "portfolio-research": {"provider_health", "framework_matrix", "research_portfolio", "job_status", "cancel_queued_job"},
    "strategy-evaluation": {
        "framework_matrix",
        "run_backtest",
        "evaluate_strategy",
        "get_signal_history",
        "get_forward_performance",
    },
    "multi-agent-research": {
        "agent_capabilities",
        "submit_agent_research",
        "agent_task_status",
        "agent_task_result",
        "cancel_agent_task",
    },
}


def _mcp_tools() -> set[str]:
    tree = ast.parse(SERVER.read_text(encoding="utf-8"))
    return {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and any(
            isinstance(decorator, ast.Call)
            and isinstance(decorator.func, ast.Attribute)
            and decorator.func.attr == "tool"
            and isinstance(decorator.func.value, ast.Name)
            and decorator.func.value.id == "server"
            for decorator in node.decorator_list
        )
    }


def main() -> int:
    manifest = json.loads((PLUGIN / "plugin.json").read_text(encoding="utf-8-sig"))
    connection = json.loads((PLUGIN / "mcp.json").read_text(encoding="utf-8-sig"))
    if manifest.get("name") != "alphamosaic":
        raise ValueError("plugin manifest name must be alphamosaic")
    server = connection.get("mcpServers", {}).get("alphamosaic-local", {})
    if server.get("type") != "stdio" or server.get("command") != "alphamosaic":
        raise ValueError("expected the local alphamosaic stdio MCP configuration")

    tools = _mcp_tools()
    results = []
    for skill, required in SKILLS.items():
        path = PLUGIN / "skills" / skill / "SKILL.md"
        content = path.read_text(encoding="utf-8-sig")
        frontmatter = re.match(r"\A---\s*\n(.*?)\n---", content, re.DOTALL)
        name = re.search(r"(?m)^name:\s*([a-z0-9-]+)\s*$", frontmatter.group(1)) if frontmatter else None
        if not name or name.group(1) != skill:
            raise ValueError(f"{path} has missing or mismatched Skill frontmatter")
        if missing := required - tools:
            raise ValueError(f"{path} references MCP tools not exposed by server.py: {sorted(missing)}")
        if missing_text := {tool for tool in required if f"`{tool}`" not in content}:
            raise ValueError(f"{path} does not mention required tools: {sorted(missing_text)}")
        if skill != "strategy-evaluation" and "15 minutes" not in content:
            raise ValueError(f"{path} must bound async polling")
        if skill != "strategy-evaluation" and skill != "multi-agent-research" and "READY" not in content:
            raise ValueError(f"{path} must document the READY success state")
        results.append({"skill": skill, "tools": sorted(required), "status": "READY"})

    print(json.dumps({
        "status": "READY",
        "local_mcp": "READY",
        "chatgpt_remote": "NOT_VERIFIED",
        "skills": results,
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
