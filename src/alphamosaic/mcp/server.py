"""Unified least-privilege MCP surface for local and remote transports."""

import asyncio
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations

from alphamosaic.agents.workflow import ResearchPlanRequest
from alphamosaic.core.service import ApplicationService
from alphamosaic.experiments.runner import ExperimentConfig
from alphamosaic.mcp.jobs import JobManager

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


def create_server(
    service: ApplicationService | None = None, *, profile: Literal["full", "agent"] = "full",
) -> MCPServer:
    if profile not in {"full", "agent"}:
        raise ValueError("profile must be full or agent")
    application = service or ApplicationService()
    jobs = JobManager(home=application.home)

    stopped = False
    active_transports = 0

    @asynccontextmanager
    async def lifespan(server: MCPServer) -> AsyncIterator[None]:
        nonlocal jobs, stopped, active_transports
        if stopped:
            jobs = JobManager(home=application.home)
            stopped = False
        active_transports += 1
        try:
            yield
        finally:
            active_transports -= 1
            if not active_transports:
                jobs.close()
                stopped = True

    server = MCPServer(
        "AlphaMosaic",
        lifespan=lifespan,
        instructions=(
            "Research only. Start one study, poll research_status, then reuse its run_id for evidence. "
            "Cite evidence_refs. Missing values stay unknown. Historical replay is not forward performance. "
            "Only freeze paper signals when explicitly requested. No broker execution."
            if profile == "agent" else
            "Research-only financial intelligence. Sourced or missing values only; broker execution disabled."
        ),
    )

    @server.tool(annotations=_local_write())
    def cancel_queued_job(job_id: str) -> dict[str, Any]:
        """Cancel work that has not started; running work cannot be force-cancelled."""
        return jobs.cancel(job_id)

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

    if profile == "agent":
        @server.tool(annotations=_external_write())
        def research_start(
            symbols: list[str] | None = None, limit: int = 5, top: int = 3,
            extended: bool = False, freeze: bool = False, strategy: str = "multi_factor",
            fee_bps: float = 10, slippage_bps: float = 5,
        ) -> dict[str, Any]:
            """Start a study of 1..10 US tickers or omit symbols for discovery (limit 1..10). Return up to top (1..5) candidates. Extended requests longer history. Freeze paper signals only with explicit consent. Strategies include multi_factor, diversified_tilt, price_strength, filing_strength, earnings_core, filing_strength_buffer and earnings_core_buffer. Filing strategies need SEC contact and dated 10-Ks. Buffer rules retain eligible prior targets within 1.5 times the new position count. Selection baskets freeze only on request. Costs are one-way basis points (0..1000)."""
            if symbols is not None:
                checked = _symbols(symbols, minimum=1, maximum=10)
                if isinstance(checked, dict):
                    return {"status": "INVALID_INPUT", "diagnostics": ["expected 1..10 valid US tickers"]}
                symbols = checked
            if not (1 <= limit <= 10 and 1 <= top <= 5 and 0 <= fee_bps <= 1000 and 0 <= slippage_bps <= 1000):
                return {"status": "INVALID_INPUT", "diagnostics": ["study bounds exceeded"]}
            strategy = strategy.lower()
            available = application.study_strategies()
            if strategy not in available:
                return {"status": "INVALID_INPUT", "diagnostics": ["registered study strategy required"],
                        "available": sorted(available)}
            key = repr(("agent", symbols, limit, top, extended, freeze, strategy, fee_bps, slippage_bps))
            try:
                job_id = jobs.submit(lambda: application.agent_study(
                    symbols, limit=limit, top=top, extended=extended, freeze=freeze,
                    strategy=strategy, fee_bps=fee_bps, slippage_bps=slippage_bps,
                ), key=key)
            except ValueError:
                return {"status": "BUSY", "diagnostics": ["job capacity reached"]}
            return {"status": "QUEUED", "job_id": job_id}

        @server.tool(annotations=_local_read())
        async def research_status(job_id: str) -> dict[str, Any]:
            """Poll QUEUED or RUNNING. READY or DEGRADED with run_id enables research_evidence. Other states are terminal."""
            if not re.fullmatch("[a-f0-9]{32}", job_id):
                return {"status": "INVALID_INPUT", "diagnostics": ["invalid job id"]}
            state = await asyncio.to_thread(jobs.status, job_id)
            receipt = {k: state[k] for k in ("job_id", "status", "persistence_error") if k in state}
            result = state.get("result")
            if isinstance(result, dict) and all(k in result for k in ("run_id", "status", "acceptance", "cutoff")):
                receipt.update(run_id=result["run_id"], study_status=result["status"],
                               acceptance=result["acceptance"], cutoff=result["cutoff"])
            elif state.get("diagnostics"):
                receipt["diagnostics"] = [str(item)[:128] for item in state["diagnostics"][:3]]
            elif state["status"] in {"READY", "DEGRADED"}:
                receipt.update(status="FAILED", diagnostics=["not a research study"])
            return receipt

        @server.tool(annotations=_local_read())
        async def research_evidence(
            run_id: str,
            section: Literal["overview", "stock", "portfolio", "strategy", "sources", "selection", "forward"] = "overview",
            symbol: str | None = None,
            followup_run_id: str | None = None,
        ) -> dict[str, Any]:
            """Read one verified section from a completed study without fetching data. Supply symbol for stock, optionally for sources. Selection shows the latest basket. Forward accepts a later followup_run_id for a frozen basket only. Cite run_id and evidence_refs. Ratios are fractions."""
            if not re.fullmatch("[a-f0-9]{32}", run_id):
                return {"status": "INVALID_INPUT", "diagnostics": ["invalid run id"]}
            if symbol is not None:
                symbol = symbol.strip().upper()
                if not _SYMBOL.fullmatch(symbol) or section not in {"stock", "sources"}:
                    return {"status": "INVALID_INPUT", "diagnostics": ["symbol only for stock or sources"]}
            elif section == "stock":
                return {"status": "INVALID_INPUT", "diagnostics": ["stock requires symbol"]}
            if followup_run_id is not None and (
                section != "forward" or not re.fullmatch("[a-f0-9]{32}", followup_run_id)
            ):
                return {"status": "INVALID_INPUT", "diagnostics": ["invalid forward study reference"]}
            if section == "forward":
                return await asyncio.to_thread(application.selection_forward, run_id, followup_run_id)
            try:
                return await asyncio.to_thread(application.research_evidence, run_id, section, symbol)
            except (ValueError, OSError, KeyError, TypeError):
                return {"status": "DEGRADED", "run_id": run_id, "section": section,
                        "diagnostics": ["REPORT_VERIFICATION_FAILED"], "broker_enabled": False}

        @server.tool(annotations=_local_read())
        async def research_scenario(
            run_id: str, strategy: str | None = None, fee_bps: float | None = None,
            slippage_bps: float | None = None,
        ) -> dict[str, Any]:
            """Replay the same verified universe and cutoff with optional study strategy (filing selectors need saved filings) or one-way cost changes (0..1000 bps). Omitted inputs stay unchanged. Delta is scenario minus baseline. No fetch, report writes or paper signals."""
            if not re.fullmatch("[a-f0-9]{32}", run_id):
                return {"status": "INVALID_INPUT", "diagnostics": ["invalid run id"]}
            try:
                return await asyncio.to_thread(
                    application.research_scenario, run_id, strategy, fee_bps, slippage_bps,
                )
            except (ValueError, OSError, KeyError, TypeError):
                return {"status": "DEGRADED", "run_id": run_id, "broker_enabled": False,
                        "diagnostics": ["SCENARIO_VERIFICATION_OR_REPLAY_FAILED"]}

        from alphamosaic.mcp.agent import register_notes

        register_notes(server, application)
        return server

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
        return {"status": "READY", "job_id": jobs.submit(lambda: application.reconcile_research_plan(plan_id), returns_record=True),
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
    async def scan_market(universe_limit: int = 30, top: int = 10, symbols: list[str] | None = None) -> dict[str, Any]:
        """Fetch bounded market data, persist a scan report, and return its run ID and evidence."""
        if symbols is not None:
            checked = _symbols(symbols, minimum=1, maximum=100)
            if isinstance(checked, dict):
                return checked
            symbols = checked
        report = await asyncio.to_thread(application.scan, universe_limit=universe_limit, top=top, symbols=symbols, persist=True)
        return {"status": "READY" if report.status.value == "OK" else "DEGRADED", "report": report.model_dump(mode="json", exclude={"source_batches", "runtime_manifest"})}

    @server.tool(annotations=_external_write())
    def run_study(symbols: list[str] | None = None, limit: int = 5, top: int = 3,
                  strategy: str = "multi_factor", fee_bps: float = 10,
                  slippage_bps: float = 5, freeze: bool = False) -> dict[str, Any]:
        """Queue a one-snapshot scan, candidate research and portfolio replay. Poll job_status, then get_study_report. Freeze records prospective paper signals only if explicitly requested."""
        if symbols is not None:
            checked = _symbols(symbols, minimum=1, maximum=10)
            if isinstance(checked, dict):
                return checked
            symbols = checked
        if not (1 <= limit <= 10 and 1 <= top <= 5 and 0 <= fee_bps <= 1000 and 0 <= slippage_bps <= 1000):
            return {"status": "INVALID_INPUT", "diagnostics": ["study bounds exceeded"]}
        key = repr(("study", symbols, limit, top, strategy, fee_bps, slippage_bps, freeze))
        job_id = jobs.submit(lambda: application.study(symbols, limit=limit, top=top, strategy=strategy,
                             fee_bps=fee_bps, slippage_bps=slippage_bps, freeze=freeze), key=key)
        return {"status": "QUEUED", "job_id": job_id, "message": "poll job_status"}

    @server.tool(annotations=_local_read())
    async def get_study_report(run_id: str) -> dict[str, Any]:
        """Verify study checksums and load ranking, evidence, costs and walk-forward results by run ID."""
        return await asyncio.to_thread(application.study_report, run_id)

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
        return {**result, "provider_status": result["status"], "status": "READY" if result["status"] == "OK" else "DEGRADED"}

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
        job_id = jobs.submit(lambda: application.research_portfolio(checked, profile.upper()),
                             key=repr(("portfolio", checked, profile.upper())))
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
        slippage_bps: float = 5,
    ) -> dict[str, Any]:
        """Run a fixed-window historical diagnostic; accepts only the declared parameters."""
        return await asyncio.to_thread(
            application.run_backtest,
            symbol,
            strategy,
            out_of_sample,
            fee_bps,
            slippage_bps=slippage_bps,
            compare_analytics=compare_analytics,
        )

    @server.tool(annotations=_external_read())
    async def generate_investment_report(symbols: list[str], profile: str = "FAST") -> dict[str, Any]:
        """Return a sourced research-only portfolio summary for one to five tickers."""
        checked = _symbols(symbols, minimum=1, maximum=5)
        if isinstance(checked, dict):
            return checked
        return await asyncio.to_thread(application.investment_report, checked, profile.upper())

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
