"""An independent stdio catalog with no job manager, fetch, note or signal actions."""

import asyncio
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations

from alphamosaic.core.service import ApplicationService


def evidence_server(service: ApplicationService) -> MCPServer:
    server = MCPServer(
        "AlphaMosaic Evidence",
        instructions=(
            "Check existing runs by ID. Verification is local file integrity, not vendor validation. "
            "Use no rankings or deltas across unmatched studies. Never promote a historical result."
        ),
    )
    read = ToolAnnotations(
        read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False,
    )

    @server.tool(annotations=read)
    async def verify_study(run_id: str) -> dict[str, Any]:
        """Check one 32-hex market or archive run including every trial file. READY covers integrity only. Inspect study_status, acceptance, cutoff and evidence_refs separately. Ratios are fractions."""
        return await asyncio.to_thread(service.verify_study, run_id)

    @server.tool(annotations=read)
    async def compare_studies(run_ids: list[str]) -> dict[str, Any]:
        """Audit 2..5 distinct run IDs. Only matched data, costs, code and dates yield deltas versus the first run. NOT_COMPARABLE lists mismatches. Never infer a winner from different evidence."""
        return await asyncio.to_thread(service.compare_studies, run_ids)

    @server.tool(annotations=read)
    def archive_registry() -> dict[str, Any]:
        """List registered historical constituent rules and controls. Registration alone supplies no prices or verified performance."""
        return {"status": "READY", "strategies": service.archive_strategies(), "broker_enabled": False}

    @server.tool(annotations=read)
    async def forward_calendar() -> dict[str, Any]:
        """Inspect the fixed archive observation calendar and metadata receipts. No returns, paper writes or automatic unlocking."""
        return await asyncio.to_thread(service.archive_forward)

    return server
