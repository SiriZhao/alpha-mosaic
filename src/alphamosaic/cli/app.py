"""Consistent CLI over ApplicationService."""

import json
import subprocess
import sys
from datetime import date
from importlib.util import find_spec
from pathlib import Path
from typing import Literal

import typer

from alphamosaic.core.contracts import Status
from alphamosaic.core.progress import StudyProgress
from alphamosaic.core.service import ApplicationService
from alphamosaic.screening.universe import UniverseManager

app = typer.Typer(no_args_is_help=True, pretty_exceptions_show_locals=False, help="AlphaMosaic: research only, no broker execution")
mcp_app = typer.Typer(no_args_is_help=True)
app.add_typer(mcp_app, name="mcp")


def output(value: object) -> None:
    typer.echo(json.dumps(value, indent=2, allow_nan=False, default=str))


@app.command()
def doctor() -> None:
    """Installation health, market calendar and permissions (no live network probe)."""
    service = ApplicationService()
    output({**service.status(), "home": str(service.home)})


@app.command()
def terminal(port: int = typer.Option(8501, min=1, max=65535)) -> None:
    """Run the optional local Streamlit workspace on loopback."""
    if find_spec("streamlit") is None or find_spec("plotly") is None:
        raise typer.BadParameter("Install the terminal extra, or run uv run --locked --extra terminal alphamosaic terminal")
    from alphamosaic import __file__ as package

    code = subprocess.call([
        sys.executable, "-m", "streamlit", "run", str(Path(package).parent / "ui" / "app.py"),
        "--server.address", "127.0.0.1", "--server.port", str(port), "--server.headless=true",
        "--browser.gatherUsageStats=false", "--theme.base=dark", "--theme.primaryColor=#60d7bf",
        "--theme.backgroundColor=#0b111b", "--theme.secondaryBackgroundColor=#142135",
    ])
    raise typer.Exit(code)


def _receipt(data: dict) -> None:
    output(data)
    if data["status"] != "READY":
        raise typer.Exit(2)


@app.command("verify-study")
def verify_study(run_id: str) -> None:
    """Verify a saved market or historical run including all trial checksums."""
    _receipt(ApplicationService().verify_study(run_id))


@app.command("compare-studies")
def compare_studies(run_ids: list[str]) -> None:
    """Compare two to five saved runs, computing deltas only for matched evidence."""
    _receipt(ApplicationService().compare_studies(run_ids))


@app.command("register-study-dataset")
def register_study_dataset(run_id: str) -> None:
    """Register an existing study's price histories and SPY for local experiments."""
    _receipt(ApplicationService().register_study_dataset(run_id))


@app.command("archive-study")
def archive_study(full: bool = False, resume: str | None = None) -> None:
    """Compare historical S&P constituents with SPTR. --full runs all registered trials."""
    service = ApplicationService()
    try:
        result = service.archive_study(full, resume, lambda stage: typer.echo(stage, err=True))
    except (OSError, ValueError, KeyError, ArithmeticError) as error:
        typer.echo(f"Archive study blocked: {error}. Use archive-runs for recovery.", err=True)
        raise typer.Exit(1) from error
    output(result)
    if result["status"] != "READY":
        raise typer.Exit(1)


@app.command("archive-forward")
def archive_forward() -> None:
    """Check the prospective observation calendar and local receipt chain without unsealing."""
    item = ApplicationService().archive_forward()
    output(item)
    if item["status"] == "BLOCKED":
        raise typer.Exit(2)


@app.command("archive-runs")
def archive_runs() -> None:
    """Show resumption IDs and progress, including interrupted local jobs."""
    service = ApplicationService()
    output({"archive": service.archive_location(), "home": service.home, "runs": service.archive_runs()})


@app.command("archive-cancel")
def archive_cancel(run_id: str) -> None:
    """Request cooperative cancellation. Completed trials can be resumed."""
    try:
        output(ApplicationService().archive_cancel(run_id))
    except (OSError, ValueError) as error:
        raise typer.BadParameter(str(error)) from error


@app.command("archive-report")
def archive_report(run_id: str, strategy: str | None = None, bp: int = 15,
                   exclude_top: bool = False, audit: bool = False) -> None:
    """Read a verified offline comparison, optionally excluding the top contributor per rule."""
    service = ApplicationService()
    try:
        if audit:
            service.archive_report(run_id, audit=True)
        output(service.archive_scenario(run_id, strategy, bp, exclude_top))
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise typer.BadParameter(str(error)) from error


@app.command("research-demo")
def research_demo(sessions: int = typer.Option(504, min=80, max=2000), seed: int = 42) -> None:
    """Register clearly labelled synthetic data without network access."""
    output(ApplicationService().research_demo(sessions, seed))


@app.command("experiment")
def run_experiment(config: Path = typer.Argument(..., exists=True, dir_okay=False)) -> None:
    """Run a bounded local experiment from a versioned JSON configuration."""
    result = ApplicationService().research_experiment(json.loads(config.read_text(encoding="utf-8")))
    output({k: result.get(k) for k in ("experiment_id", "status", "acceptance", "analysis", "error")})
    if result["status"] != "COMPLETED":
        raise typer.Exit(1)


@app.command("experiments")
def research_experiments() -> None:
    """List successful, interrupted and failed local experiments."""
    output(ApplicationService().research_experiments())


@app.command("plan-research")
def plan_research(config: Path = typer.Argument(..., exists=True, dir_okay=False)) -> None:
    """Freeze an explicit bounded experiment grid before inspecting its results."""
    output(ApplicationService().plan_research(json.loads(config.read_text(encoding="utf-8"))))


@app.command("run-research-plan")
def run_research_plan(plan_id: str) -> None:
    """Execute a frozen local plan with per-worker deadlines and a durable audit."""
    service = ApplicationService()
    result = service.run_research_plan(plan_id)
    output(service.research_plan_report(plan_id))
    if result["status"] != "COMPLETED":
        raise typer.Exit(1)


@app.command("research-plans")
def research_plans() -> None:
    """List locally frozen research plans without executing them."""
    output(ApplicationService().research_plans())


@app.command("reconcile-research-plan")
def reconcile_research_plan(plan_id: str) -> None:
    """Inspect and close interrupted saved attempts; never execute or retry trials."""
    service = ApplicationService()
    try:
        state = service.reconcile_research_plan(plan_id)
    except (ValueError, OSError) as exc:
        output({"status": "RECONCILIATION_BLOCKED", "reason": str(exc)})
        raise typer.Exit(1) from exc
    try:
        output(service.research_plan_report(plan_id))
    except (ValueError, OSError) as exc:
        output({**state, "report_status": "BLOCKED", "report_error": str(exc)})
        raise typer.Exit(1) from exc


@app.command()
def providers() -> None:
    """Installed provider capabilities and availability boundaries."""
    output(ApplicationService().providers())


@app.command()
def integrations() -> None:
    """List upstream and commercial integration status without making network calls."""
    output(ApplicationService().integrations())


@app.command()
def frameworks() -> None:
    """Audit external framework maturity without installing optional dependencies."""
    output(ApplicationService().framework_matrix())


@app.command("agent-capabilities")
def agent_capabilities() -> None:
    """Inspect external Agent runtimes and durable task evidence without submitting work."""
    output(ApplicationService().agent_capabilities())


@app.command("agent-task-status")
def agent_task_status(task_id: str) -> None:
    """Read a durable external Agent task state."""
    output(ApplicationService().agent_task_status(task_id))


@app.command("agent-submit")
def agent_submit(prompt: str, idempotency_key: str) -> None:
    """Submit one bounded external Agent research prompt."""
    output(ApplicationService().submit_agent_research(prompt, idempotency_key))


@app.command("agent-cancel")
def agent_cancel(task_id: str) -> None:
    """Request cancellation without retrying the external task."""
    output(ApplicationService().cancel_agent_task(task_id))


@app.command("agent-task-result")
def agent_task_result(task_id: str) -> None:
    """Read a terminal external Agent result and its evidence."""
    output(ApplicationService().agent_task_result(task_id))


@app.command("portfolio-optimizer")
def portfolio_optimizer(config: Path = typer.Argument(..., exists=True, dir_okay=False)) -> None:
    """Run the optional PyPortfolioOpt adapter from a fixed dated-price JSON input."""
    payload = json.loads(config.read_text(encoding="utf-8"))
    service = ApplicationService()
    dates = [date.fromisoformat(value) for value in payload["dates"]]
    output(
        service.optimize_portfolio(
            payload["prices"],
            dates,
            lower_bound=payload.get("lower_bound", 0.0),
            upper_bound=payload.get("upper_bound", 1.0),
            data_quality=payload.get("data_quality", "MISSING"),
            source_references=payload.get("source_references"),
        )
    )


@app.command()
def research(
    symbols: str,
    profile: str = typer.Option("FAST", case_sensitive=False),
) -> None:
    """Run bounded multi-source research for up to five screened candidates."""
    try:
        result = ApplicationService().research([item.strip().upper() for item in symbols.split(",")], profile.upper())
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    ready = bool(result) and all(d["fused_signal"]["sources"] for d in result)
    output({"status": "READY" if ready else "DEGRADED", "research_only": True, "broker_enabled": False, "profile": profile.upper(), "decisions": result})
    if not ready:
        raise typer.Exit(2)


@app.command()
def scan(
    universe_limit: int = typer.Option(30, min=1, max=100),
    top: int = typer.Option(10, min=1, max=10),
    symbols: str | None = None,
    universe_file: Path | None = typer.Option(None, exists=True, dir_okay=False),
    evaluate: bool = True,
    strata_json: str | None = None,
) -> None:
    """Discover a live US pool or use an explicit list; save JSON/Markdown research."""
    if sum(value is not None for value in (symbols, universe_file, strata_json)) > 1:
        raise typer.BadParameter("choose symbols or universe-file")
    service = ApplicationService()
    try:
        universe = (
            UniverseManager(service.provider).imported(universe_file) if universe_file else None
        )
        if strata_json:
            strata = json.loads(strata_json)
            if not isinstance(strata, dict) or any(not isinstance(values, list) or any(not isinstance(symbol, str) for symbol in values) for values in strata.values()):
                raise ValueError("strata-json must map style names to symbol arrays")
            universe = UniverseManager(service.provider).stratified(strata, universe_limit)
        report = service.scan(
            universe_limit,
            top,
            symbols.split(",") if symbols is not None else None,
            universe,
            evaluate=evaluate,
        )
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    output(
        {
            "report_directory": str(service.store.root / report.run_id),
            **report.model_dump(mode="json", exclude={"source_batches"}),
        }
    )
    if report.status == Status.EMPTY:
        raise typer.Exit(2)


@app.command()
def opportunities(
    mode: str = typer.Option("FAST", case_sensitive=False),
    universe_limit: int = typer.Option(30, min=1, max=100),
    top: int = typer.Option(10, min=1, max=10),
    deep: int = typer.Option(3, min=1, max=3),
    pool: str = typer.Option("BROAD_LIQUIDITY"),
    symbols: str | None = None,
    resume: bool = typer.Option(False, help="Resume the same-day checkpoint when available"),
) -> None:
    """Run bounded universe discovery, ranking and optional top-three research."""
    try:
        result = ApplicationService().discover_opportunities(
            mode.upper(), universe_limit, top, deep, pool.upper(),
            [x.strip().upper() for x in symbols.split(",")] if symbols else None,
            resume,
        )
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    output(result)
    if not result["summaries"]:
        raise typer.Exit(2)


@app.command()
def analyze(symbol: str, fundamentals: bool = False) -> None:
    """Get an evidence-labelled stock snapshot; optionally fetch financial statements."""
    service = ApplicationService(fundamentals=True if fundamentals else None)
    try:
        result = service.analyze(symbol)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    output(result)
    if result["status"] != "OK":
        raise typer.Exit(2)


@app.command()
def strategies() -> None:
    """List transparent research baselines and unconfigured engine status."""
    from alphamosaic.backtesting.strategies import StrategyRegistry
    from alphamosaic.integrations.lean import LeanAdapter

    output({"strategies": StrategyRegistry().list(), "lean": LeanAdapter().health()})


@app.command()
def backtest(symbols: str, strategy: str = "momentum", fee_bps: float = 10, slippage_bps: float = 5, out_of_sample: bool = True) -> None:
    """Run a sourced reconstructed-history replay; no alpha certification."""
    try:
        result = ApplicationService().run_backtest(symbols, strategy, out_of_sample, fee_bps, slippage_bps)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    output(result)
    if "result" not in result:
        raise typer.Exit(2)


@app.command()
def forward_init(initial_cash: float = 100_000) -> None:
    """Initialize a separate empty paper record; idempotent, no fills."""
    output(ApplicationService().initialize_forward(initial_cash))


@app.command("forward-evaluate")
def forward_evaluate(signal_id: str) -> None:
    """Evaluate one frozen signal using newly fetched provider observations."""
    try:
        output(ApplicationService().evaluate_forward(signal_id))
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc


@app.command()
def report(run_id: str | None = None, finalize: bool = False) -> None:
    """Query the latest validated local report (no new request)."""
    service = ApplicationService()
    if finalize:
        if run_id is None:
            raise typer.BadParameter("finalize requires explicit run-id")
        output({"report_directory": str(service.store.finalize(run_id))})
    else:
        result = service.store.get(run_id) if run_id else service.store.latest()
        output(result.model_dump(mode="json") if result else {"status": "NO_REPORT"})


@app.command()
def compare(symbols: str) -> None:
    """Compare 2–10 stocks at one cutoff with a cross-sectional ranking."""
    try:
        result = ApplicationService().compare(symbols.split(","))
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    output(result)
    if result["status"] != "READY":
        raise typer.Exit(2)


@app.command()
def portfolio(symbols: str, profile: str = "FAST") -> None:
    """Research a 1–5 stock portfolio, preserving evidence and disagreements."""
    try:
        result = ApplicationService().research_portfolio(symbols.split(","), profile)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    output(result)
    if result["status"] != "READY":
        raise typer.Exit(2)


@app.command()
def study(
    symbols: str | None = typer.Argument(None, help="Comma-separated stocks. Omit to discover a current US sample."),
    limit: int = typer.Option(5, min=1, max=10),
    top: int = typer.Option(3, min=1, max=5),
    strategy: str = "multi_factor",
    fee_bps: float = typer.Option(10, min=0, max=1000),
    slippage_bps: float = typer.Option(5, min=0, max=1000),
    extended: bool = typer.Option(False, help="Request up to two years from Market History. Allow 31 seconds per uncached series."),
    freeze: bool = typer.Option(False, help="Freeze the latest selection basket or, for other strategies, directional paper signals."),
    full: bool = False,
) -> None:
    """Scan, research and replay one frozen universe. Save Markdown, JSON and checksums."""
    try:
        if extended:
            typer.echo("Market History extended preview. Allow 31 s per uncached series, including SPY and QQQM.", err=True)
        progress = StudyProgress(lambda message: typer.echo(message, err=True))
        service = ApplicationService(extended=True, progress=progress) if extended else ApplicationService()
        study = service.study(symbols.split(",") if symbols is not None else None, limit=limit, top=top,
                              strategy=strategy, fee_bps=fee_bps, slippage_bps=slippage_bps, freeze=freeze)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    if full:
        output({"report": str(service.store.root / study["run_id"] / "study.md"), **study})
    else:
        result = study["strategy"].get("result", {})
        walk = result.get("walk_forward", {})
        output({
            "status": study["status"], "run_id": study["run_id"], "cutoff": study["cutoff"],
            "acceptance": study["acceptance"], "scan_status": study["scan_status"],
            "report": str(service.store.root / study["run_id"] / "study.md"),
            "universe": study["universe"], "exclusions": study["exclusions"],
            "ranking": [{k: row[k] for k in ("ticker", "rank", "score", "factor_coverage", "missing_fields")} for row in study["ranking"]],
            "strategy": strategy, "observations": result.get("observations"),
            **{key: study[key] for key in ("selection", "selection_forward") if key in study},
            "total_execution_cost_usd": result.get("total_execution_cost_usd"),
            "metrics": result.get("metrics"), "benchmark_status": result.get("benchmark_status"),
            "walk_forward_reason": walk.get("reason"),
            "next_step": ("滚动验证需至少 189 日。运行 alphamosaic study "
                          + ",".join(study["universe"]) + " --extended"
                          if walk.get("reason") == "INSUFFICIENT_OOS_SAMPLE" and not extended else None),
            "walk_forward_status": walk.get("status"), "folds": len(walk.get("folds", [])),
            "out_of_sample_metrics": walk.get("pooled_metrics"),
            "benchmark_consistency": walk.get("benchmark_consistency"),
            "same_universe_control": walk.get("same_universe_control"),
            "diagnostics": study["strategy"].get("diagnostics", []),
            "provider_failures": study["strategy"].get("provider_failures", {}),
            "frozen_signal_ids": study["frozen_signal_ids"],
            "broker_enabled": False, "alpha_status": study["alpha_status"],
        })
    if study["status"] != "COMPLETED":
        raise typer.Exit(2)


@app.command("study-report")
def study_report(run_id: str) -> None:
    """Verify the saved bundle and read the full research summary without a network call."""
    try:
        result = ApplicationService().study_report(run_id)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    output(result)
    if result["status"] == "NO_REPORT":
        raise typer.Exit(2)


@app.command("study-forward")
def study_forward(run_id: str, followup_run_id: str | None = None) -> None:
    """Inspect an explicitly frozen selection, optionally against a later verified run."""
    result = ApplicationService().selection_forward(run_id, followup_run_id)
    output(result)
    if result["status"] not in {"PENDING_HORIZON", "OBSERVED_DIAGNOSTIC"}:
        raise typer.Exit(2)


@app.command("study-scenario")
def study_scenario(
    run_id: str,
    strategy: str | None = typer.Option(None, help="Registered study strategy. A filing replay needs saved 10-K history."),
    fee_bps: float | None = typer.Option(None, min=0, max=1000),
    slippage_bps: float | None = typer.Option(None, min=0, max=1000),
) -> None:
    """Compare an alternative with the saved study on exactly the same data, offline."""
    try:
        result = ApplicationService().research_scenario(run_id, strategy, fee_bps, slippage_bps)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise typer.BadParameter("Study verification or replay failed") from exc
    output(result)
    if result["status"] != "READY":
        raise typer.Exit(2)


@app.command("forward-status")
def forward_status(symbol: str | None = None) -> None:
    """List frozen signals and mature outcomes, optionally filtered by symbol."""
    service = ApplicationService()
    output({**service.forward_performance(symbol), "signals": service.signal_history(symbol)["signals"]})


@mcp_app.command("serve")
def mcp_serve(
    http: bool = False, port: int = typer.Option(8000, min=1, max=65535),
    agent: bool = typer.Option(False, "--agent", help="Compact host-model tools and local notes."),
    profile: Literal["full", "agent", "evidence", "lab"] | None = typer.Option(
        None, help="Choose one tool catalog. Evidence and lab run on local stdio only."
    ),
) -> None:
    """Start MCP on stdio or opt into loopback Streamable HTTP at /mcp."""
    from alphamosaic.mcp.server import create_server

    if agent and profile is not None:
        raise typer.BadParameter("Use --profile or --agent, not both")
    selected = profile or ("agent" if agent else "full")
    if http:
        if selected not in ("full", "agent"):
            raise typer.BadParameter("The lab and evidence catalogs are local stdio only")
        import uvicorn

        from alphamosaic.mcp.remote import create_remote_app

        try:
            http_app = create_remote_app(profile="agent" if selected == "agent" else "full")
        except ValueError as exc:
            raise typer.BadParameter(str(exc)) from exc
        uvicorn.run(http_app, host="127.0.0.1", port=port)
    else:
        create_server(profile=selected).run(transport="stdio")


if __name__ == "__main__":
    app()
