"""Real local MCP handshake and read-only invocation; no market API calls."""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import PaginatedRequestParams


async def main(home: str | None = None, run_id: str | None = None) -> None:
    root = Path(__file__).resolve().parents[1]
    env = {"PYTHONPATH": str(root / "src")}
    if home:
        env["ALPHAMOSAIC_HOME"] = home
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "alphamosaic.cli.app", "mcp", "serve"],
        env=env,
        cwd=str(root),
    )
    async with stdio_client(params) as streams:
        async with ClientSession(*streams, read_timeout_seconds=30) as session:
            initialized = await session.initialize()
            tools = []
            cursor = None
            while True:
                page = await session.list_tools(
                    params=PaginatedRequestParams(cursor=cursor) if cursor else None
                )
                tools.extend(page.tools)
                if page.next_cursor is None:
                    break
                cursor = page.next_cursor
            if len(tools) != 37 or len({tool.name for tool in tools}) != 37:
                raise RuntimeError(f"expected 37 unique MCP tools, received {len(tools)}")
            if any(not tool.description for tool in tools):
                raise RuntimeError("every registered MCP tool must provide an agent-facing description")
            result = await session.call_tool("get_system_status", {})
            if result.is_error:
                raise RuntimeError("MCP read-only invocation failed")
            payload = result.structured_content
            if payload is None:
                for item in result.content:
                    if item.type == "text":
                        payload = json.loads(item.text)
                        break
            if not isinstance(payload, dict) or payload.get("broker_enabled") is not False:
                raise RuntimeError("MCP research safety contract failed")
            if run_id:
                ranking = await session.call_tool("rank_opportunities", {"run_id": run_id})
                if ranking.is_error or ranking.structured_content is None or ranking.structured_content.get("run_id") != run_id:
                    raise RuntimeError("MCP ranking run-id mismatch")
            print(json.dumps({"status": "PASSED", "protocol_version": initialized.protocol_version, "tool_count": len(tools), "invocation": "get_system_status", "ranking_run_id": run_id, "broker_enabled": False, "remote_chatgpt": "NOT_VERIFIED"}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--home")
    parser.add_argument("--run-id")
    args = parser.parse_args()
    asyncio.run(main(args.home, args.run_id))
