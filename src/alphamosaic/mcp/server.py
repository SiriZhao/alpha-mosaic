"""Unified least-privilege MCP surface for local and remote transports."""

import asyncio
import re
import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations

from alphamosaic.agents.workflow import ResearchPlanRequest
from alphamosaic.core.service import ApplicationService
from alphamosaic.experiments.runner import ExperimentConfig


class JobManager:
    def __init__(self, max_jobs: int = 32, max_workers: int = 2) -> None:
        if not 1 <= max_workers <= max_jobs <= 128:
            raise ValueError("bounded job/worker limits required")
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="alphamosaic-job")
        self._jobs: dict[str, Future[Any]] = {}
        self._max_jobs = max_jobs
        self._lock = threading.RLock()

    def submit(self, function: Callable[[], Any]) -> str:
        with self._lock:
            if len(self._jobs) >= self._max_jobs:
                expired = next((key for key, future in self._jobs.items() if future.done()), None)
                if expired is not None:
                    del self._jobs[expired]
                else:
                    raise ValueError("local job quota exhausted; wait for an existing job")
            job_id = uuid4().hex
            self._jobs[job_id] = self._executor.submit(function)
            return job_id

    def cancel(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return {"status": "UNKNOWN_OR_EXPIRED", "job_id": job_id}
            cancelled = job.cancel()
        return {"status": "CANCELLED" if cancelled else "ALREADY_FINISHED" if job.done() else "RUNNING_USE_DECLARED_WORKER_DEADLINE", "job_id": job_id}

    def status(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            return {"status": "FAILED", "job_id": job_id, "diagnostics": ["unknown or expired job; persisted experiments/plans remain inspectable"]}
        if job.cancelled():
            return {"status": "CANCELLED", "job_id": job_id}
        if not job.done():
            return {"status": "RUNNING" if job.running() else "QUEUED", "job_id": job_id}
        try:
            result = job.result()
            status = (
                result.get("status")
                if isinstance(result, dict) and result.get("status") in {"FAILED", "CANCELLED", "DEGRADED"}
                else "READY"
            )
            if status in {"FAILED", "CANCELLED"}:
                return {
                    "status": status,
                    "job_id": job_id,
                    "diagnostics": result.get("diagnostics", []),
                }
            return {"status": status, "job_id": job_id, "result": result}
        except Exception as exc:
            return {"status": "FAILED", "job_id": job_id, "diagnostics": [type(exc).__name__]}


_SYMBOL = re.compile(r"^[A-Z][A-Z0-9.-]{0,14}$")


def _symbols(values: list[str], *, minimum: int, maximum: int) -> list[str] | dict[str, Any]:
    normalized = list(dict.fromkeys(item.strip().upper() for item in values if isinstance(item, str)))
    if not minimum <= len(normalized) <= maximum:
        return {"status": "INVALID_INPUT", "diagnostics": [f"symbols must contain {minimum}..{maximum} unique values"]}
    invalid = [item for item in normalized if not _SYMBOL.fullmatch(item)]
    if invalid:
        return {"status": "INVALID_INPUT", "diagnostics": [f"invalid symbol: {item}" for item in invalid]}
    return normalized


def _annotations(idempotent: bool = True, *, read_only: bool = True, open_world: bool = False) -> ToolAnnotations:
    return ToolAnnotations(read_only_hint=read_only, destructive_hint=False, idempotent_hint=idempotent, open_world_hint=open_world)


def _local_read() -> ToolAnnotations:
    return _annotations(open_world=False)


def _local_write(*, idempotent: bool = False) -> ToolAnnotations:
    return _annotations(idempotent, read_only=False, open_world=False)


def _external_read(*, idempotent: bool = True) -> ToolAnnotations:
    return _annotations(idempotent, open_world=True)


def _external_write(*, idempotent: bool = False) -> ToolAnnotations:
    return _annotations(idempotent, read_only=False, open_world=True)


def create_server(service: ApplicationService | None = None) -> MCPServer:
    application = service or ApplicationService()
    jobs = JobManager()
    server = MCPServer(
        "AlphaMosaic",
        instructions="Research-only financial intelligence. Sourced or missing values only; broker execution disabled.",
    )

    @server.tool(annotations=_local_read())
    def system_status() -> dict[str, Any]:
        """Return local runtime, configured providers, integrations, and research-only safety state."""
        return {"status": "READY", "checked_at": datetime.now(UTC).isoformat(), **application.status()}

    @server.tool(annotations=_local_read())
    def provider_health() -> dict[str, Any]:
        """Check configured data-provider health; health does not validate an investment signal."""
        return application.provider_health()

    @server.tool(annotations=_local_read())
    def framework_matrix() -> list[dict[str, Any]]:
        """List registered frameworks and their declared capabilities and readiness."""
        return application.framework_matrix()

    @server.tool(annotations=_local_read())
    def agent_capabilities() -> dict[str, Any]:
        """Inspect configured Agent frameworks and explicit maturity evidence without submitting work."""
        return application.agent_capabilities()

    @server.tool(annotations=_external_write())
    def submit_agent_research(prompt: str, idempotency_key: str) -> dict[str, Any]:
        """Submit one bounded TradingAgents research prompt; external model/data usage may incur quota or cost."""
        return application.submit_agent_research(prompt, idempotency_key)

    @server.tool(annotations=_local_read())
    def agent_task_status(task_id: str) -> dict[str, Any]:
        """Read durable Agent task state after submission, including interrupted and unknown states."""
        return application.agent_task_status(task_id)

    @server.tool(annotations=_local_read())
    def agent_task_result(task_id: str) -> dict[str, Any]:
        """Read a terminal Agent result with sources, missing citations, usage and evidence IDs."""
        return application.agent_task_result(task_id)

    @server.tool(annotations=_external_write())
    def cancel_agent_task(task_id: str) -> dict[str, Any]:
        """Request cancellation of an owned external Agent task; no replacement call is started."""
        return application.cancel_agent_task(task_id)

    @server.tool(annotations=_local_read())
    def research_datasets() -> list[dict[str, Any]]:
        """List local versioned datasets; no arbitrary filesystem access."""
        return application.research_datasets()

    @server.tool(annotations=_local_read())
    def research_experiments() -> list[dict[str, Any]]:
        """List locally saved research experiments."""
        return application.research_experiments()

    @server.tool(annotations=_local_write())
    def plan_research(config: ResearchPlanRequest) -> dict[str, Any]:
        """Validate and persist a bounded, immutable research plan from a registered dataset."""
        return application.plan_research(config.model_dump(mode="json"))

    @server.tool(annotations=_external_write())
    def run_research_plan(plan_id: str) -> dict[str, Any]:
        """Queue execution for a saved plan; retain job_id and poll job_status."""
        application.research_plan(plan_id)
        return {"status": "READY", "job_id": jobs.submit(lambda: application.run_research_plan(plan_id))}

    @server.tool(annotations=_local_write())
    def reconcile_research_plan(plan_id: str) -> dict[str, Any]:
        """Inspect interrupted local attempts and close their audit; never retry trials."""
        application.research_plan(plan_id)
        return {"status": "READY", "job_id": jobs.submit(lambda: application.reconcile_research_plan(plan_id)),
                "message": "Local saved-evidence reconciliation only; no experiments rerun. Poll job_status."}

    @server.tool(annotations=_local_read())
    def research_plan_status(plan_id: str) -> dict[str, Any]:
        """Read saved plan state and execution history by plan ID."""
        return application.research_plan(plan_id)

    @server.tool(annotations=_local_read())
    def research_plan_report(plan_id: str) -> dict[str, Any]:
        """Read a saved research plan report by plan ID."""
        return application.research_plan_report(plan_id)

    @server.tool(annotations=_local_write())
    def cancel_queued_job(job_id: str) -> dict[str, Any]:
        """Cancel work that has not started; running work cannot be force-cancelled."""
        return jobs.cancel(job_id)

    @server.tool(annotations=_local_write())
    def run_research_experiment(config: ExperimentConfig) -> dict[str, Any]:
        """Run a typed bounded local simulation; no broker or external code execution."""
        checked = config.model_dump(mode="json")
        job_id = jobs.submit(lambda: application.research_experiment(checked))
        return {"status": "READY", "job_id": job_id, "message": "local research only; poll job_status"}

    @server.tool(annotations=_local_read())
    def compare_research_experiments(experiment_ids: list[str]) -> dict[str, Any]:
        """Compare one to ten saved local experiments."""
        return application.research_comparison(experiment_ids)

    @server.tool(annotations=_external_write())
    async def scan_market(universe_limit: int = 30, top: int = 10) -> dict[str, Any]:
        """Fetch bounded market data, persist a scan report, and return its run ID and evidence."""
        report = await asyncio.to_thread(application.scan, universe_limit=universe_limit, top=top, persist=True)
        return {"status": "READY" if report.status.value == "OK" else "DEGRADED", "report": report.model_dump(mode="json", exclude={"source_batches"})}

    @server.tool(annotations=_external_write())
    def discover_opportunities(mode: str = "FAST", universe_limit: int = 30, top: int = 10,
                               deep: int = 3, pool: str = "BROAD_LIQUIDITY",
                               symbols: list[str] | None = None, resume: bool = False) -> dict[str, Any]:
        """Queue bounded opportunity discovery; retain job_id and poll job_status."""
        job_id = jobs.submit(lambda: application.discover_opportunities(mode, universe_limit, top, deep, pool, symbols, resume))
        return {"status": "READY", "job_id": job_id, "message": "poll job_status"}

    @server.tool(annotations=_local_read())
    def rank_opportunities(run_id: str | None = None) -> dict[str, Any]:
        """Read heuristic candidate ranking for the specified scan run, or latest when omitted."""
        return application.ranking(run_id)

    @server.tool(annotations=_external_read())
    async def analyze_stock(symbol: str) -> dict[str, Any]:
        """Fetch a sourced company snapshot; preserve provider evidence and missing fields."""
        result = await asyncio.to_thread(application.analyze, symbol)
        return {"status": "READY" if result["status"] == "OK" else "DEGRADED", **result}

    @server.tool(annotations=_external_read())
    async def compare_stocks(symbols: list[str]) -> dict[str, Any]:
        """Compare two to ten distinct tickers using configured market data providers."""
        checked = _symbols(symbols, minimum=2, maximum=10)
        if isinstance(checked, dict):
            return checked
        return await asyncio.to_thread(application.compare, checked)

    @server.tool(annotations=_external_write())
    def research_portfolio(symbols: list[str], profile: str = "FAST") -> dict[str, Any]:
        """Queue research for one to five tickers; retain job_id and poll job_status."""
        checked = _symbols(symbols, minimum=1, maximum=5)
        if isinstance(checked, dict):
            return checked
        job_id = jobs.submit(lambda: application.research_portfolio(checked, profile.upper()))
        return {"status": "READY", "job_id": job_id, "message": "research job accepted; poll job_status"}

    @server.tool(annotations=_local_read())
    def job_status(job_id: str) -> dict[str, Any]:
        """Read queued work status; READY/DEGRADED results are included only when available."""
        return jobs.status(job_id)

    @server.tool(annotations=_external_read())
    async def evaluate_strategy(symbol: str, strategy: str = "momentum") -> dict[str, Any]:
        """Run the registered strategy diagnostic with its fixed out-of-sample evaluation."""
        return await asyncio.to_thread(application.evaluate_strategy, symbol, strategy)

    @server.tool(annotations=_external_read())
    async def run_backtest(
        symbol: str,
        strategy: str = "momentum",
        out_of_sample: bool = False,
        fee_bps: float = 10,
        compare_analytics: bool = False,
    ) -> dict[str, Any]:
        """Run a fixed-window historical diagnostic; accepts only the declared parameters."""
        return await asyncio.to_thread(
            application.run_backtest,
            symbol,
            strategy,
            out_of_sample,
            fee_bps,
            compare_analytics=compare_analytics,
        )

    @server.tool(annotations=_local_read())
    def get_signal_history(symbol: str | None = None) -> dict[str, Any]:
        """Read frozen paper signal records, optionally filtered by ticker."""
        return application.signal_history(symbol)

    @server.tool(annotations=_local_read())
    def get_forward_performance(symbol: str | None = None) -> dict[str, Any]:
        """Read forward paper outcomes and pending sample counts."""
        return application.forward_performance(symbol)

    @server.tool(annotations=_external_write())
    def evaluate_forward(signal_id: str) -> dict[str, Any]:
        """Fetch provider observations and append outcomes for a frozen paper signal."""
        return application.evaluate_forward(signal_id)

    @server.tool(annotations=_external_read())
    def generate_investment_report(symbols: list[str], profile: str = "FAST") -> dict[str, Any]:
        """Return a sourced research-only portfolio summary for one to five tickers."""
        checked = _symbols(symbols, minimum=1, maximum=5)
        if isinstance(checked, dict):
            return checked
        return application.investment_report(checked, profile.upper())

    @server.tool(annotations=_local_read())
    def get_system_status() -> dict[str, Any]:
        """Compatibility alias for system_status."""
        return system_status()

    @server.tool(annotations=_local_read())
    def list_providers() -> list[dict[str, Any]]:
        """List configured providers and their latest health metadata."""
        return application.providers()

    @server.tool(annotations=_external_write())
    async def scan_opportunities(universe_limit: int = 30, top: int = 10) -> dict[str, Any]:
        """Compatibility alias for scan_market with the same bounded arguments."""
        return await scan_market(universe_limit, top)

    @server.tool(annotations=_external_read())
    async def get_stock_snapshot(symbol: str) -> dict[str, Any]:
        """Compatibility alias for analyze_stock."""
        return await analyze_stock(symbol)

    @server.tool(annotations=_local_read())
    def get_candidate_ranking(run_id: str | None = None) -> dict[str, Any]:
        """Compatibility alias for rank_opportunities, including its optional run ID."""
        return rank_opportunities(run_id)

    @server.tool(annotations=_local_read())
    def get_research_report() -> dict[str, Any]:
        """Read the most recently saved local scan report, if one exists."""
        return application.latest_report()

    return server
