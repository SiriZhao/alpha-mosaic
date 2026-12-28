"""Validate the portable AlphaMosaic agent package without network access."""

import json
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins" / "alphamosaic"
REQUIRED_SKILLS = {
    "market-scan": "scan_market",
    "stock-analysis": "analyze_stock",
    "portfolio-research": "research_portfolio",
    "strategy-evaluation": "run_backtest",
    "multi-agent-research": "submit_agent_research",
    "evidence-audit": "verify_study",
    "experiment-plan": "plan_research",
}


def main() -> int:
    plugin = json.loads((PLUGIN / "plugin.json").read_text(encoding="utf-8"))
    mcp = json.loads((PLUGIN / "mcp.json").read_text(encoding="utf-8"))
    assert plugin["name"] == "alphamosaic"
    assert plugin["version"] == tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    server = mcp["mcpServers"]["alphamosaic-local"]
    assert server["type"] == "stdio"
    assert server["command"] == "alphamosaic" and server["args"] == ["mcp", "serve"]
    assert set(mcp["mcpServers"]) == {"alphamosaic-local", "alphamosaic-evidence"}
    assert mcp["mcpServers"]["alphamosaic-evidence"] == {
        "type": "stdio", "command": "alphamosaic", "args": ["mcp", "serve", "--profile", "evidence"]
    }
    assert {p.parent.name for p in PLUGIN.glob("skills/*/SKILL.md")} == set(REQUIRED_SKILLS)
    results: list[dict[str, str]] = []
    for directory, tool in REQUIRED_SKILLS.items():
        path = PLUGIN / "skills" / directory / "SKILL.md"
        text = path.read_text(encoding="utf-8")
        if tool not in text:
            raise AssertionError(f"{path} does not reference MCP tool {tool}")
        results.append({"skill": directory, "tool": tool, "status": "READY"})
    print(json.dumps({"status": "READY", "local_mcp": "READY", "remote_chatgpt": "NOT_VERIFIED", "skills": results}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
