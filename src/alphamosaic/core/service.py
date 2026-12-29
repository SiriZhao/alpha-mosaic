"""The single application orchestration boundary used by CLI and MCP."""

import hashlib
import json
import platform
import re
import sqlite3
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any
from uuid import uuid4

from alphamosaic import __version__
from alphamosaic.backtesting.diagnostic import trend_diagnostic
from alphamosaic.backtesting.models import ReplayConfig, ReplayDataset
from alphamosaic.backtesting.replay import PaperReplayEngine
from alphamosaic.backtesting.selection import FILING_SELECTORS, SELECTORS, select
from alphamosaic.backtesting.strategies import StrategyRegistry
from alphamosaic.core.contracts import (
    DataBatch,
    DataQuality,
    DecisionProposal,
    ProviderEvidence,
    ScanReport,
    Status,
    utc_now,
)
from alphamosaic.core.progress import StudyProgress
from alphamosaic.core.settings import Settings
from alphamosaic.data.validation import completed_session, market_state, validate_batch
from alphamosaic.evaluation.engine_comparison import compare_engine_paths
from alphamosaic.evaluation.registry import EvaluationEvidence, EvaluationRegistry
from alphamosaic.evaluation.validation import experiment, summarize, walk_forward
from alphamosaic.integrations.frameworks import FrameworkIntegrationMatrix
from alphamosaic.integrations.lean import LeanAdapter
from alphamosaic.integrations.registry import IntegrationRegistry
from alphamosaic.portfolio.forward import ForwardPaperStore
from alphamosaic.portfolio.risk import assess_risk, portfolio_snapshot
from alphamosaic.portfolio.selection_forward import check_basket, freeze_basket
from alphamosaic.providers.market import MarketDataProvider
from alphamosaic.providers.openbb import OpenBBDataProvider
from alphamosaic.providers.protocol import DataProvider
from alphamosaic.reporting.provenance import runtime_manifest
from alphamosaic.reporting.store import ReportStore, verify
from alphamosaic.research_engine import ResearchEngine
from alphamosaic.screening.scanner import OpportunityScanner, ResearchQueue
from alphamosaic.screening.universe import (
    Universe,
    UniverseManager,
    UniversePool,
    normalize_symbols,
)


class ApplicationService:
    def __init__(self, home: Path | None = None, provider: DataProvider | None = None, *, fundamentals: bool | None = None, extended: bool = False,
                 progress: StudyProgress | None = None):
        self.settings = Settings.load(home)
        if extended:
            market_override = self.settings.market.model_copy(update={"source": "market_history_extended"})
            self.settings = self.settings.model_copy(update={"market": market_override})
        self.home = self.settings.home
        market = self.settings.market
        self._provider_injected = provider is not None
        self.progress = progress
        self.provider: DataProvider
        if provider is None:
            router = MarketDataProvider(
                self.home, timeout=market.timeout, cache_ttl=market.cache_ttl, source=market.source,
                fundamentals=market.fundamentals if fundamentals is None else fundamentals,
            )
            if progress and hasattr(router, "progress"):
                router.progress = progress
            self.provider = router
        else:
            self.provider = provider
        self.store = ReportStore(self.home / "reports")
        self.lock = threading.RLock()
        self.research_engine = ResearchEngine(self.provider, self.home)
        from alphamosaic.opportunity_pipeline import OpportunityDiscoveryPipeline
        self.opportunity_pipeline = OpportunityDiscoveryPipeline(self)
        self._experiment_runner: Any = None
        self._research_workflow: Any = None
        self._tradingagents_adapter: Any = None
        self._external_registry: Any = None

    def research_workflow(self) -> Any:
        from alphamosaic.agents.workflow import ResearchWorkflow
        with self.lock:
            if self._research_workflow is None:
                self._research_workflow = ResearchWorkflow(self.home)
            return self._research_workflow

    def plan_research(self, config: dict[str, Any]) -> dict[str, Any]:
        from alphamosaic.agents.workflow import ResearchPlanRequest
        return self.research_workflow().create(ResearchPlanRequest.model_validate(config))

    def run_research_plan(self, plan_id: str) -> dict[str, Any]:
        return self.research_workflow().run(plan_id)

    def reconcile_research_plan(self, plan_id: str) -> dict[str, Any]:
        """Review and terminalize an interrupted local plan without executing a trial."""
        return self.research_workflow().reconcile(plan_id)

    def research_plan(self, plan_id: str) -> dict[str, Any]:
        from alphamosaic.agents.workflow import ResearchWorkflow
        return ResearchWorkflow(self.home, read_only=True).status(plan_id)

    def research_plans(self) -> list[dict[str, Any]]:
        from alphamosaic.agents.workflow import ResearchPlanStore
        return ResearchPlanStore.recent(self.home / "research_plans")

    def research_plan_report(self, plan_id: str) -> dict[str, Any]:
        from alphamosaic.agents.workflow import ResearchWorkflow
        return ResearchWorkflow(self.home, read_only=True).report(plan_id)

    def experiment_runner(self) -> Any:
        """One bounded local research executor shared by every application surface."""
        from alphamosaic.experiments.runner import ExperimentRunner
        with self.lock:
            if self._experiment_runner is None:
                self._experiment_runner = ExperimentRunner(self.home)
            return self._experiment_runner

    def research_demo(self, sessions: int = 504, seed: int = 42) -> dict[str, Any]:
        """Register deterministic synthetic evidence; never invoke a market API."""
        from alphamosaic.data.datasets import synthetic_demo
        if not 80 <= sessions <= 2000:
            raise ValueError("demo sessions must be in 80..2000")
        return self.experiment_runner().datasets.save(synthetic_demo(sessions, seed))

    def research_datasets(self) -> list[dict[str, Any]]:
        from alphamosaic.common.paths import unredirected
        from alphamosaic.data.datasets import DatasetStore
        root = unredirected(self.home / "datasets")
        return DatasetStore(root, initialize=False).list() if root.exists() else []

    def archive_forward(self) -> dict[str, Any]:
        """Inspect calendar and digest receipts only. No projection of unseen returns."""
        from alphamosaic.enhanced.forward import observation_status
        return observation_status(self.home)

    def archive_strategies(self) -> list[dict[str, Any]]:
        return StrategyRegistry().archive()

    def archive_runs(self) -> list[dict[str, Any]]:
        from alphamosaic.enhanced.store import Experiments
        return Experiments(self.home).list()

    def archive_location(self) -> Path | None:
        from alphamosaic.enhanced.store import archive_path
        return archive_path(self.home)

    def archive_study(self, full: bool = False, resume: str | None = None,
                      progress: Callable[[str], None] | None = None,
                      cancelled: Callable[[], bool] | None = None) -> dict[str, Any]:
        from alphamosaic.enhanced.store import Experiments
        return Experiments(self.home).execute(full, resume, progress, cancelled)

    def archive_cancel(self, run_id: str) -> dict[str, Any]:
        from alphamosaic.enhanced.store import Experiments
        return Experiments(self.home).cancel(run_id)

    def archive_report(self, run_id: str, *, audit: bool = False) -> dict[str, Any]:
        from alphamosaic.enhanced.store import Experiments
        self._study_kind(run_id)  # Reject ambiguous market/archive identifiers.
        return Experiments(self.home).read(run_id, audit=audit)

    def archive_scenario(self, run_id: str, strategy: str | None = None, bp: float = 15,
                         exclude_top: bool = False, *, chart: bool = False) -> dict[str, Any]:
        from alphamosaic.enhanced.store import Experiments
        self._study_kind(run_id)
        return Experiments(self.home).project(run_id, strategy, bp, exclude_top, chart)

    def research_strategies(self) -> list[dict[str, Any]]:
        return StrategyRegistry().list()

    def research_experiment(self, config: dict[str, Any]) -> dict[str, Any]:
        from alphamosaic.experiments.runner import ExperimentConfig
        return self.experiment_runner().run(ExperimentConfig.model_validate(config))

    def research_experiments(self) -> list[dict[str, Any]]:
        from alphamosaic.common.paths import unredirected
        from alphamosaic.experiments.runner import ExperimentStore
        root = unredirected(self.home / "experiments")
        return ExperimentStore(root, initialize=False).list() if root.exists() else []

    def research_result(self, experiment_id: str) -> dict[str, Any]:
        from alphamosaic.experiments.runner import ExperimentStore
        return ExperimentStore(self.home / "experiments", initialize=False).load(experiment_id)

    def research_comparison(self, experiment_ids: list[str]) -> dict[str, Any]:
        from alphamosaic.experiments.runner import compare_experiments
        if not 1 <= len(experiment_ids) <= 10:
            raise ValueError("compare 1..10 experiments")
        return compare_experiments([self.research_result(i) for i in experiment_ids])

    def status(self) -> dict[str, Any]:
        now = utc_now()
        dependencies = {}
        for name in (
            "pydantic",
            "mcp",
            "openbb-core",
            "openbb-nasdaq",
            "openbb-sec",
            "quantstats",
            "PyPortfolioOpt",
            "exchange-calendars",
            "numpy",
            "pyarrow",
            "pandas",
            "typer",
        ):
            try:
                dependencies[name] = version(name)
            except PackageNotFoundError:
                dependencies[name] = "NOT_INSTALLED"
        return {
            "name": "AlphaMosaic",
            "version": __version__,
            "python": platform.python_version(),
            "checked_at": now.isoformat(),
            "market": market_state(now),
            "completed_session": str(completed_session(now)),
            "broker_enabled": False,
            "mode": "RESEARCH_ONLY",
            "signal_validity": "NO_VALIDATED_ALPHA",
            "dependencies": dependencies,
            "market_settings": self.settings.market.model_dump(),
            "providers": self.providers(),
            "integrations": self.integrations(),
        }

    def providers(self) -> list[dict[str, Any]]:
        from alphamosaic.providers.sec_edgar import SecEdgarAdapter
        adapters = [self.provider.health(), SecEdgarAdapter(self.home / "sec-cache").health()]
        if isinstance(self.provider, MarketDataProvider) and self.provider.source != "openbb":
            adapters.append(OpenBBDataProvider(self.home).health())
        return [item.model_dump(mode="json") for item in adapters]

    def discover_opportunities(
        self, mode: str = "FAST", universe_limit: int = 30, top: int = 10, deep: int = 3,
        pool: str = "BROAD_LIQUIDITY", symbols: list[str] | None = None, resume: bool = False,
    ) -> dict[str, Any]:
        report = self.opportunity_pipeline.run(mode, universe_limit, top, deep, UniversePool(pool), symbols, resume)
        return report.model_dump(mode="json", exclude={"scan": {"source_batches", "runtime_manifest"}})

    def provider_health(self) -> dict[str, Any]:
        return {
            "status": "READY" if self.provider.health().status == Status.OK else "DEGRADED",
            "providers": self.providers(),
        }

    def integrations(self) -> list[dict[str, Any]]:
        return [item.model_dump(mode="json") for item in IntegrationRegistry().records()]

    def tradingagents_adapter(self) -> Any:
        """Return the single configured TradingAgents CLI adapter."""
        from alphamosaic.integrations.tradingagents_cli import TradingAgentsCLIAdapter

        with self.lock:
            if self._tradingagents_adapter is None:
                self._tradingagents_adapter = TradingAgentsCLIAdapter(self.home)
                from alphamosaic.integrations.external_registry import ExternalAdapterRegistry

                self._external_registry = ExternalAdapterRegistry()
                self._external_registry.register(self._tradingagents_adapter)
            return self._tradingagents_adapter

    def external_adapter_registry(self) -> Any:
        self.tradingagents_adapter()
        return self._external_registry

    def agent_capabilities(self) -> dict[str, Any]:
        """Report framework maturity from explicit observations only."""
        registry = self.external_adapter_registry()
        adapter = registry.get("tradingagents")
        observations = [
            adapter.discover(),
            adapter.inspect(),
            adapter.authentication_status(),
            adapter.validate_configuration(),
            adapter.health_check(),
        ]
        return {
            "frameworks": [
                {
                    "framework_id": adapter.metadata.framework_id,
                    "framework_name": adapter.metadata.framework_name,
                    "framework_version": adapter.metadata.framework_version,
                    "adapter_version": adapter.metadata.adapter_version,
                    "capabilities": list(adapter.metadata.supported_capabilities),
                    "license": adapter.metadata.license,
                    "observations": [
                        {
                            "operation": item.operation.value,
                            "status": item.status,
                            "maturity": [state.value for state in item.maturity],
                            "details": item.details,
                            "diagnostics": list(item.diagnostics),
                            "observed_at": item.observed_at.isoformat(),
                        }
                        for item in observations
                    ],
                    "tasks": adapter.list_tasks(limit=20),
                }
            ],
            "broker_enabled": False,
            "research_only": True,
        }

    def submit_agent_research(self, prompt: str, idempotency_key: str) -> dict[str, Any]:
        from alphamosaic.integrations.external_contracts import ExternalTaskRequest

        if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 4000:
            return {"status": "INVALID_INPUT", "diagnostics": ["prompt must be 1..4000 characters"]}
        if not isinstance(idempotency_key, str) or not 1 <= len(idempotency_key) <= 256:
            return {"status": "INVALID_INPUT", "diagnostics": ["idempotency_key must be 1..256 characters"]}
        request = ExternalTaskRequest(
            request_id=uuid4().hex,
            capability="research",
            payload={"prompt": prompt.strip()},
            idempotency_key=idempotency_key,
        )
        observation = self.tradingagents_adapter().submit_task(request)
        return {
            "status": observation.status,
            "task_id": observation.details.get("task_id"),
            "details": observation.details,
            "diagnostics": list(observation.diagnostics),
            "observed_at": observation.observed_at.isoformat(),
        }

    def agent_task_status(self, task_id: str) -> dict[str, Any]:
        observation = self.tradingagents_adapter().get_task_status(task_id)
        return {
            "status": observation.status,
            "details": observation.details,
            "diagnostics": list(observation.diagnostics),
            "observed_at": observation.observed_at.isoformat(),
        }

    def agent_task_result(self, task_id: str) -> dict[str, Any]:
        observation = self.tradingagents_adapter().get_task_result(task_id)
        return {
            "status": observation.status,
            "details": observation.details,
            "diagnostics": list(observation.diagnostics),
            "observed_at": observation.observed_at.isoformat(),
        }

    def cancel_agent_task(self, task_id: str) -> dict[str, Any]:
        observation = self.tradingagents_adapter().cancel_task(task_id)
        return {
            "status": observation.status,
            "details": observation.details,
            "diagnostics": list(observation.diagnostics),
            "observed_at": observation.observed_at.isoformat(),
        }

    def portfolio_optimizer_status(self) -> dict[str, Any]:
        from alphamosaic.portfolio.pypfopt_adapter import PyPortfolioOptAdapter

        return PyPortfolioOptAdapter.status()

    def optimize_portfolio(
        self,
        prices: Mapping[str, Sequence[float]],
        dates: list[date],
        *,
        lower_bound: float = 0.0,
        upper_bound: float = 1.0,
        data_quality: str = "MISSING",
        source_references: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        from alphamosaic.portfolio.pypfopt_adapter import PyPortfolioOptAdapter

        return PyPortfolioOptAdapter().optimize_min_volatility(
            prices,
            dates,
            lower_bound=lower_bound,
            upper_bound=upper_bound,
            data_quality=data_quality,
            source_references=source_references,
        )

    def framework_matrix(self) -> list[dict[str, Any]]:
        """Return an auditable dependency/engine/validation matrix."""
        return FrameworkIntegrationMatrix().as_dict()

    def research(self, symbols: list[str], profile: str = "FAST") -> list[dict[str, Any]]:
        symbols = normalize_symbols(symbols)
        if not 1 <= len(symbols) <= 5:
            raise ValueError("research requires 1..5 symbols")
        return self.research_portfolio(symbols, profile)["decisions"]

    def compare(self, symbols: list[str]) -> dict[str, Any]:
        symbols = normalize_symbols(symbols)
        if not 2 <= len(symbols) <= 10:
            raise ValueError("compare requires 2..10 distinct symbols")
        report = self.scan(symbols=symbols, persist=False, evaluate=False)
        snapshots = [self._snapshot(s, DataBatch.model_validate(report.source_batches[s]), report.cutoff)
                     for s in symbols]
        return {
            "status": "READY" if all(item["status"] == "OK" for item in snapshots) else "DEGRADED",
            "cutoff": report.cutoff.isoformat(),
            "ranking": [row.model_dump(mode="json") for row in report.candidates],
            "exclusions": report.exclusions,
            "symbols": snapshots,
        }

    def research_portfolio(self, symbols: list[str], profile: str = "FAST") -> dict[str, Any]:
        symbols = normalize_symbols(symbols)
        if not 1 <= len(symbols) <= 5:
            raise ValueError("portfolio research requires 1..5 distinct symbols")
        if profile.upper() not in {"FAST", "BALANCED", "DEEP"}:
            raise ValueError("profile must be FAST, BALANCED or DEEP")
        end = completed_session(utc_now())
        batches = self._histories(list(dict.fromkeys([*symbols, "SPY"])), end - timedelta(days=190), end)
        cutoff = utc_now()
        risk = portfolio_snapshot({s: batches[s] for s in symbols}, cutoff)
        decisions = [d.model_dump(mode="json") for d in self.research_engine.research(
            symbols, profile.upper(), batches=batches, cutoff=cutoff if profile.upper() == "FAST" else None
        )]
        return {
            "status": "READY" if risk["status"] == "COMPUTED" and all(d["fused_signal"]["sources"] for d in decisions) else "DEGRADED",
            "broker_enabled": False,
            "portfolio": risk,
            "decisions": decisions,
        }

    def _for_selector(self, strategy: str) -> "ApplicationService":
        # Only explicit filing strategies opt into the adapter. Keep the shared
        # provider (including its SEC consent and the extended price route) intact.
        if (strategy in FILING_SELECTORS and not self._provider_injected
                and isinstance(self.provider, MarketDataProvider) and not self.provider.fundamentals):
            return ApplicationService(
                home=self.home, fundamentals=True, progress=self.progress,
                extended=self.settings.market.source == "market_history_extended",
            )
        return self

    def run_backtest(
        self,
        symbol: str,
        strategy: str = "momentum",
        out_of_sample: bool = False,
        fee_bps: float = 10,
        slippage_bps: float = 5,
        compare_analytics: bool = False,
    ) -> dict[str, Any]:
        started = time.monotonic()
        strategy = strategy.lower()
        if strategy not in {i["name"] for i in StrategyRegistry().list()}:
            return {"status": "BLOCKED", "diagnostics": ["unknown baseline strategy"]}
        if strategy.lower() in {"quality", "value", "ai_rating", "signal_consensus"}:
            return {
                "status": "BLOCKED",
                "diagnostics": ["MISSING_LICENSED_VERIFIED_PIT_SIGNAL_SERIES"],
            }
        config = ReplayConfig(fee_bps=fee_bps, slippage_bps=slippage_bps,
                              decision_frequency="WEEKLY" if strategy.lower().startswith("weekly_") else "DAILY")
        symbols = normalize_symbols(symbol.split(","))
        if not 1 <= len(symbols) <= 10:
            raise ValueError("backtest requires 1..10 explicit symbols")
        end = completed_session(utc_now())
        start = end - timedelta(days=750)
        requested = list(dict.fromkeys([*symbols, "SPY", "QQQM"]))
        batches = self._for_selector(strategy)._histories(requested, start, end)
        return self._replay(symbols, batches, utc_now(), strategy, config,
                            out_of_sample, compare_analytics, started)

    def _replay(
        self, symbols: list[str], batches: dict[str, DataBatch], cutoff: datetime,
        strategy: str, config: ReplayConfig, out_of_sample: bool,
        compare_analytics: bool, started: float,
    ) -> dict[str, Any]:
        failures = {}
        for s, batch in batches.items():
            if batch.status != Status.OK:
                failures[s] = batch.status.value
            elif not batch.identity or batch.identity.symbol != s or len(batch.bars) < 65:
                failures[s] = "IDENTITY_OR_HISTORY_INVALID"
            elif batch.bars[-1].data_quality != DataQuality.FIXTURE:
                flags = validate_batch(batch.identity, batch.bars, cutoff, purpose="PRICE_BENCHMARK" if s in ("SPY", "QQQM") else "PRICE_FACTORS")
                if flags:
                    failures[s] = ",".join(flags)
        if not symbols or any(s in failures or s not in batches for s in symbols):
            return {
                "status": "DEGRADED",
                "diagnostics": ["REQUESTED_HISTORY_UNAVAILABLE"],
                "provider_failures": failures,
                "broker_enabled": False,
            }
        bases = {batches[s].bars[-1].adjustment_policy for s in symbols}
        qualities = {batches[s].bars[-1].data_quality for s in symbols}
        if len(bases) != 1 or len(qualities) != 1:
            return {"status": "BLOCKED", "diagnostics": ["INCOMPATIBLE_PRICE_SERIES"]}
        for s in ("SPY", "QQQM"):
            if s not in failures and (s not in batches or batches[s].bars[-1].adjustment_policy not in bases
                                      or batches[s].bars[-1].data_quality not in qualities):
                failures[s] = "INCOMPATIBLE_OR_MISSING_BENCHMARK"
        valid_batches = {s: batches[s] for s in symbols if batches[s].identity is not None}
        filings = []
        if strategy in FILING_SELECTORS:
            for symbol, batch in valid_batches.items():
                facts = batch.fundamentals
                if facts is None:
                    continue
                if (facts.symbol != symbol or facts.known_at > cutoff
                        or facts.data_quality in {DataQuality.MODEL_INFERENCE, DataQuality.MISSING}
                        or (facts.data_quality != DataQuality.FIXTURE and facts.currency != "USD")
                        or any(r.symbol != symbol or (r.source == "FIXTURE") != (facts.data_quality == DataQuality.FIXTURE)
                               or (r.source != "FIXTURE" and facts.provenance.get("cik", "").lstrip("0") != str(r.cik))
                               for r in facts.annual_filings)):
                    return {"status": "BLOCKED", "diagnostics": ["INVALID_FILING_IDENTITY_OR_CUTOFF"],
                            "broker_enabled": False}
                filings.extend(facts.annual_filings)
        if strategy in SELECTORS:
            if len(symbols) < 2 or any(len(b.bars) < 126 for b in valid_batches.values()):
                return {"status": "BLOCKED", "diagnostics": ["NEED_TWO_STOCKS_AND_126_SESSIONS"],
                        "broker_enabled": False}
            if strategy in FILING_SELECTORS and len({f.symbol for f in filings}) < 2:
                return {"status": "BLOCKED", "diagnostics": ["NEED_TWO_DATED_10K_HISTORIES",
                            "Set ALPHAMOSAIC_SEC_USER_AGENT to real name and email. Run a new extended study with this filing strategy."],
                        "provider_failures": {s: "MISSING_ANNUAL_FILINGS" for s in symbols
                                              if not any(f.symbol == s for f in filings)},
                        "broker_enabled": False}
        data = ReplayDataset(
            annual_filings=filings,
            bars={s: item.bars for s, item in valid_batches.items()},
            identities={
                s: item.identity for s, item in valid_batches.items() if item.identity is not None
            },
            cutoff=cutoff,
            mode="RECONSTRUCTED_DIAGNOSTIC",
        )
        benchmarks = {s: batches[s].bars for s in ("SPY", "QQQM") if s not in failures}
        try:
            replay = PaperReplayEngine().run(
                data, StrategyRegistry().get(strategy.lower()), strategy.lower(), config
            )
            summary = summarize(replay, benchmarks, cutoff=data.cutoff)
            result = {"replay": replay.model_dump(mode="json"), **summary}
            if strategy in SELECTORS:
                result["selection"] = select(
                    {s: [bar.close for bar in rows[-126:]] for s, rows in data.bars.items()},
                    data.annual_filings, cutoff, config, strategy,
                    prior_target=tuple(replay.signals[-1].weights) if replay.signals else (),
                ).report()
                if not replay.fills:
                    return {"status": "BLOCKED", "diagnostics": ["NO_EXECUTED_SELECTION"],
                            "selection": result["selection"], "broker_enabled": False}
            if out_of_sample:
                result["walk_forward"] = walk_forward(data, config, strategy.lower(), benchmarks=benchmarks)
            if compare_analytics:
                try:
                    result["framework_comparison"] = compare_engine_paths(data, strategy.lower(), config)
                except ImportError:
                    result["framework_comparison"] = {
                        "status": "NOT_CONFIGURED", "diagnostics": ["QUANTSTATS_OPTIONAL_EXTRA_REQUIRED"]
                    }
        except ValueError as exc:
            return {"status": "BLOCKED", "diagnostics": ["REPLAY_DATA_CONTRACT_REJECTED", str(exc)]}
        evidence = EvaluationEvidence(
            strategy=strategy.lower(),
            run_id=uuid4().hex,
            acceptance=replay.acceptance,
            replay_completed=True,
        )
        return {
            "status": "DEGRADED",
            "symbols": symbols,
            "strategy": strategy.lower(),
            "execution_status": "COMPLETED",
            "acceptance": replay.acceptance,
            "cutoff": cutoff.isoformat(),
            "result": result,
            "evaluation_state": EvaluationRegistry().evaluate(evidence),
            "provider_failures": failures,
            "elapsed_seconds": time.monotonic() - started,
            "diagnostics": replay.diagnostics,
            "alpha_status": "NO_DEMONSTRATED_ALPHA",
            "provider_evidence": {s: [e.model_dump(mode="json") for e in batch.evidence] for s, batch in batches.items()},
            "broker_enabled": False,
        }

    def evaluate_strategy(self, symbol: str, strategy: str = "momentum") -> dict[str, Any]:
        return self.run_backtest(symbol, strategy, out_of_sample=True)

    def backtest_experiment(
        self, data: ReplayDataset, benchmarks: dict, config: ReplayConfig | None = None
    ) -> dict[str, Any]:
        started = time.monotonic()
        result = experiment(data, benchmarks, config or ReplayConfig())
        run_id = uuid4().hex
        result.update(
            {
                "run_id": run_id,
                "created_at": utc_now().isoformat(),
                "elapsed_seconds": time.monotonic() - started,
                "external_engine_health": LeanAdapter().health(),
                "evaluation_states": [
                    EvaluationRegistry().evaluate(
                        EvaluationEvidence(
                            strategy=name,
                            run_id=run_id,
                            acceptance=result["acceptance"],
                            replay_completed=item["status"] == "COMPUTED",
                        )
                    )
                    for name, item in result["strategies"].items()
                ],
            }
        )
        root = self.home / "backtests" / run_id
        root.mkdir(parents=True, exist_ok=False)
        (root / "report.json").write_text(
            json.dumps(result, indent=2, allow_nan=False), encoding="utf-8"
        )
        lines = [
            "# AlphaMosaic backtest experiment",
            f"Run: {run_id}",
            f"Acceptance: {result['acceptance']}",
            f"Alpha status: {result['alpha_status']}",
            "",
            "| Strategy | Status | Net return | CAGR | Max drawdown |",
            "|---|---|---|---|---|",
        ]
        for name, item in result["strategies"].items():
            metrics = item.get("metrics", {})
            lines.append(
                f"| {name} | {item['status']} | {metrics.get('return')} | {metrics.get('cagr')} | {metrics.get('max_drawdown')} |"
            )
        lines.extend(
            [
                "",
                "## Limitations",
                *result["limitations"],
                "",
                "Historical OOS folds reset to fresh cash. No forward or real-account returns. Full benchmark, uncertainty, costs and ablation evidence is in report.json.",
            ]
        )
        (root / "report.md").write_text("\n".join(lines), encoding="utf-8")
        return {**result, "report_directory": str(root)}

    def compare_backtest_engines(
        self, data: ReplayDataset, strategy: str = "momentum", config: ReplayConfig | None = None
    ) -> dict[str, Any]:
        return compare_engine_paths(data, strategy, config)

    def initialize_forward(self, initial_cash: float = 100_000) -> dict[str, Any]:
        return ForwardPaperStore(self.home / "paper").initialize(initial_cash)

    def signal_history(self, symbol: str | None = None) -> dict[str, Any]:
        store = ForwardPaperStore(self.home / "paper")
        signals = store.signals(symbol)
        return {
            "status": "READY" if signals else "NOT_CONFIGURED",
            "symbol": symbol,
            "signals": signals,
            "diagnostics": [] if signals else ["no frozen forward signals"],
        }

    def forward_performance(self, symbol: str | None = None) -> dict[str, Any]:
        store = ForwardPaperStore(self.home / "paper")
        ids = {row["signal_id"] for row in store.signals(symbol)}
        outcomes = [row for row in store.outcomes() if row["signal_id"] in ids]
        return {"symbol": symbol, **store.status(), "signal_count": len(ids),
                "qualified_observations": sum(bool(row.get("qualified")) for row in outcomes),
                "outcomes": outcomes}

    def evaluate_forward(self, signal_id: str) -> dict[str, Any]:
        """Append a real provider observation batch to one frozen paper signal."""
        store = ForwardPaperStore(self.home / "paper")
        signal = next((item for item in store.signals() if item["signal_id"] == signal_id), None)
        if signal is None:
            return {"status": "NOT_CONFIGURED", "signal_id": signal_id, "diagnostics": ["unknown frozen signal"], "broker_enabled": False}
        issued = date.fromisoformat(signal["issued_at"][:10])
        end = completed_session(utc_now())
        if end <= issued:
            return {"status": "PENDING", "signal_id": signal_id, "broker_enabled": False,
                    "diagnostics": ["No completed session after issuance"]}
        start = min(issued + timedelta(days=1), end - timedelta(days=190))
        batch = self.provider.history(signal["symbol"], start, end)
        benchmark_batch = self.provider.history(signal["benchmark"], start, end)
        cutoff = utc_now()
        if batch.status != Status.OK or benchmark_batch.status != Status.OK or not batch.bars or not benchmark_batch.bars:
            return {
                "status": "DEGRADED",
                "signal_id": signal_id,
                "diagnostics": [f"price provider: {batch.status.value}", f"benchmark provider: {benchmark_batch.status.value}"],
                "broker_enabled": False,
            }
        if any(not item.identity or item.identity.symbol != symbol or not item.identity.identity_verified
               or item.bars[-1].session != end for item, symbol in
               [(batch, signal["symbol"]), (benchmark_batch, signal["benchmark"])]) or (
                   batch.bars[-1].adjustment_policy != benchmark_batch.bars[-1].adjustment_policy):
            return {"status": "DEGRADED", "signal_id": signal_id, "broker_enabled": False,
                    "diagnostics": ["Unverified or incompatible forward observations"]}
        outcomes = store.evaluate(signal_id, [b for b in batch.bars if b.session > issued],
                                  [b for b in benchmark_batch.bars if b.session > issued], cutoff=cutoff)
        return {
            "status": "READY" if any(item["status"] == "AT_HORIZON" for item in outcomes) else "DEGRADED",
            "signal_id": signal_id,
            "outcomes": outcomes,
            "broker_enabled": False,
            "data_cutoff": cutoff.isoformat(),
            "source": [batch.bars[-1].source, benchmark_batch.bars[-1].source] if batch.bars and benchmark_batch.bars else [],
        }

    def investment_report(self, symbols: list[str], profile: str = "FAST") -> dict[str, Any]:
        result = self.research_portfolio(symbols, profile)
        return {
            "status": result["status"],
            "report_type": "RESEARCH_ONLY",
            "broker_enabled": False,
            **result,
        }

    def _histories(self, requested: list[str], start: date, end: date) -> dict[str, DataBatch]:
        def fetch_history(symbol: str) -> DataBatch:
            if self.progress:
                self.progress.check()
            requested_at = utc_now()
            try:
                batch = self.provider.history(symbol, start, end)
                if self.progress:
                    self.progress.finished(symbol, batch.status.value, len(requested))
                return batch
            except (OSError, RuntimeError, ValueError) as exc:
                finished = utc_now()
                status = Status.TIMEOUT if isinstance(exc, TimeoutError) else Status.INVALID_DATA if isinstance(exc, ValueError) else Status.NETWORK_ERROR
                evidence = ProviderEvidence(
                    symbol=symbol, source=type(self.provider).__name__,
                    source_url="", observed_at=finished, known_at=finished, as_of=finished,
                    data_quality=DataQuality.MISSING, adjustment_policy="UNKNOWN",
                    provenance={"error_type": type(exc).__name__}, license_scope="NOT_VERIFIED",
                    endpoint="history", requested_at=requested_at, completed_at=finished,
                    status=status, row_count=0, fields=[], diagnostics=[f"provider exception: {type(exc).__name__}"],
                )
                return DataBatch(status=status, evidence=[evidence])
        with ThreadPoolExecutor(max_workers=3) as executor:
            batches = dict(
                zip(
                    requested,
                    executor.map(
                        fetch_history, requested
                    ),
                    strict=True,
                )
            )
        return batches

    def scan(
        self,
        universe_limit: int = 30,
        top: int = 10,
        symbols: list[str] | None = None,
        universe: Universe | None = None,
        persist: bool = True,
        evaluate: bool = True,
        *, history_days: int = 190,
    ) -> ScanReport:
        if not 1 <= universe_limit <= 100 or not 1 <= top <= 10:
            raise ValueError("universe_limit 1..100 and top 1..10 required")
        with self.lock:
            manager = UniverseManager(self.provider)
            selected = universe or (
                manager.specified(symbols)
                if symbols is not None
                else manager.discover(universe_limit)
            )
            now = utc_now()
            end = completed_session(now)
            start = end - timedelta(days=history_days)
            requested = (
                list(dict.fromkeys([*selected.symbols, "SPY", "QQQM"])) if selected.symbols else []
            )
            batches = self._histories(requested, start, end)
            cutoff = utc_now()
            candidates, exclusions, eligible = OpportunityScanner().scan(
                {symbol: batches[symbol] for symbol in selected.symbols},
                batches.get("SPY"),
                cutoff,
                top,
                qqqm=batches.get("QQQM"),
            )
            benchmark_validity = {}
            for symbol in ("SPY", "QQQM"):
                batch = batches.get(symbol)
                flags = validate_batch(batch.identity, batch.bars, cutoff, purpose="PRICE_BENCHMARK") if batch else ["NOT_REQUESTED"]
                if batch and batch.identity and batch.identity.symbol != symbol:
                    flags.append("WRONG_REQUESTED_SYMBOL")
                valid = batch is not None and batch.status == Status.OK and not flags
                benchmark_validity[symbol] = {
                    "status": "VALID_PRICE_SERIES" if valid else "BLOCKED",
                    "provider_status": batch.status.value if batch else "NOT_REQUESTED",
                    "flags": flags,
                    "diagnostics": [diagnostic for item in batch.evidence for diagnostic in item.diagnostics] if batch else [],
                    "missing_volume": sum(bar.volume is None for bar in batch.bars) if batch else None,
                    "exchange": batch.identity.exchange if batch and batch.identity else None,
                    "basis": "PRICE_RETURN_DIAGNOSTIC_NOT_TOTAL_RETURN",
                }
            benchmarks_ready = all(item["status"] == "VALID_PRICE_SERIES" for item in benchmark_validity.values())
            decisions = [
                DecisionProposal(
                    symbol=item.ticker,
                    action="RESEARCH",
                    rationale=item.reasons,
                    risk=assess_risk(item.ticker, item.factors),
                )
                for item in candidates
            ]
            evidence = (
                list(getattr(self.provider, "last_universe_evidence", []))
                if universe is None and symbols is None
                else []
            )
            evidence.extend(item for batch in batches.values() for item in batch.evidence)
            warnings = [
                "No broker execution; human review required",
                "Discovery samples currently listed US stocks, not a full-market profitability claim",
                "Historical data reconstructed at retrieval, not certified Point-in-Time",
                "Unknown adjustment, corporate actions and historical delistings prevent investment-grade backtest acceptance",
                "Fundamental/valuation factors remain null when unavailable",
                "Scan factors exclude AI opinions, news and forward outcomes",
            ]
            evaluation = None
            evaluation_status = "DISABLED_BY_REQUEST" if not evaluate else "BLOCKED_NO_CANDIDATES"
            evaluation_diagnostics = []
            if evaluate and candidates:
                try:
                    # Deterministic ticker choice, NOT selecting the highest-ranked winner.
                    target = sorted(item.ticker for item in candidates)[0]
                    evaluation = trend_diagnostic(
                        batches[target].bars,
                        {
                            symbol: batches[symbol].bars
                            for symbol in ("SPY", "QQQM")
                            if symbol in batches and benchmark_validity[symbol]["status"] == "VALID_PRICE_SERIES"
                        },
                    )
                    warnings.append(
                        f"Diagnostic instrument: {target}; current-universe selection is survivorship-biased"
                    )
                    evaluation_status = "RECONSTRUCTED_DIAGNOSTIC" if benchmarks_ready else "DEGRADED_BENCHMARK_DIAGNOSTIC"
                except (ImportError, ValueError) as exc:
                    warnings.append(f"Evaluation unavailable: {type(exc).__name__}")
                    evaluation_status = "BLOCKED_DIAGNOSTIC"
                    evaluation_diagnostics = [f"{type(exc).__name__}: {exc}"]
            quality = {bar.data_quality for batch in batches.values() for bar in batch.bars if bar.data_quality not in {DataQuality.MISSING, DataQuality.MODEL_INFERENCE}}
            if DataQuality.FIXTURE in quality and len(quality) > 1:
                raise ValueError("real and fixture candidates cannot be mixed")
            if len(candidates) < top:
                warnings.append(
                    f"Returned {len(candidates)} of {eligible} eligible candidates; no synthetic padding"
                )
            report = ScanReport(
                run_id=uuid4().hex,
                created_at=cutoff,
                cutoff=cutoff,
                status=Status.OK
                if candidates and not exclusions and benchmarks_ready and all(item.factor_coverage == 1 for item in candidates)
                else Status.PARTIAL
                if candidates
                else Status.EMPTY,
                universe_name=selected.name,
                universe_source=selected.source,
                universe_count=len(selected.symbols),
                universe_symbols=selected.symbols,
                eligible_count=eligible,
                candidates=candidates,
                research_queue=ResearchQueue().build(candidates),
                decisions=decisions,
                evidence=evidence,
                exclusions=exclusions,
                evaluation=evaluation,
                acceptance="FIXTURE" if quality == {DataQuality.FIXTURE} else "REAL_DATA" if quality else "MISSING",
                warnings=warnings,
                benchmark_validity=benchmark_validity,
                evaluation_status=evaluation_status,
                evaluation_diagnostics=evaluation_diagnostics,
                assessment={
                    "PROVIDER_HEALTH": "PER_PROVIDER_NOT_SIGNAL_VALIDITY",
                    "MARKET_DATA_VALIDITY": "VALIDATED" if eligible else "BLOCKED",
                    "BENCHMARK_VALIDITY": "VALIDATED" if benchmarks_ready else "DEGRADED",
                    "FACTOR_COVERAGE": "COMPLETE" if candidates and all(item.factor_coverage == 1 for item in candidates) else "INCOMPLETE",
                    "RESEARCH_READINESS": "PRELIMINARY_RESEARCH_ONLY" if candidates else "INSUFFICIENT_EVIDENCE",
                    "SIGNAL_VALIDITY": "NO_DEMONSTRATED_ALPHA",
                    "REPORT_VERIFICATION": "NOT_VERIFIED",
                    "SOFTWARE_ACCEPTANCE": "NOT_VERIFIED",
                    "INVESTMENT_ACTION": "NO_ACTION",
                },
                runtime_manifest=runtime_manifest(),
                exposure_diagnostics={"sector": "NOT_CONFIGURED", "style": "PRICE_FACTOR_DOMINATED", "universe": "CURRENT_SURVIVORS_NOT_HISTORICAL", "concentration": "Review sector/size exposure; no sector data inferred from ticker"},
                source_batches={symbol: batch.model_dump(mode="json") for symbol, batch in batches.items()},
            )
            if persist:
                verify(report)
                report = report.model_copy(update={"assessment": {**report.assessment, "REPORT_VERIFICATION": "PASSED"}})
                self.store.save(report)
            return report

    def analyze(self, symbol: str) -> dict[str, Any]:
        normalized = normalize_symbols([symbol])
        if len(normalized) != 1:
            raise ValueError("one symbol required")
        end = completed_session(utc_now())
        batch = self._histories(normalized, end - timedelta(days=190), end)[normalized[0]]
        return self._snapshot(normalized[0], batch, utc_now())

    @staticmethod
    def _snapshot(symbol: str, batch: DataBatch, cutoff: datetime) -> dict[str, Any]:
        from alphamosaic.factors.engine import FactorEngine

        flags = validate_batch(batch.identity, batch.bars, cutoff)
        if batch.identity and batch.identity.symbol != symbol:
            flags.append("WRONG_REQUESTED_SYMBOL")
        if any(b.data_quality in {DataQuality.MODEL_INFERENCE, DataQuality.MISSING} for b in batch.bars):
            flags.append("NOT_MARKET_OBSERVATIONS")
        if batch.fundamentals and (batch.fundamentals.known_at > cutoff or batch.fundamentals.symbol != symbol):
            flags.append("INVALID_FUNDAMENTALS")
        valid = batch.status == Status.OK and not flags
        return {
            "symbol": symbol, "status": "INVALID_DATA" if flags and batch.status == Status.OK else batch.status.value,
            "cutoff": cutoff.isoformat(),
            "factors": FactorEngine().calculate(batch.bars, [], batch.fundamentals, research_cutoff=cutoff) if valid else {},
            "identity": batch.identity.model_dump(mode="json") if batch.identity else None,
            "snapshot": batch.bars[-1].model_dump(mode="json") if valid else None,
            "fundamentals": batch.fundamentals.model_dump(mode="json") if valid and batch.fundamentals else None,
            "evidence": [item.model_dump(mode="json") for item in batch.evidence],
            "flags": flags,
            "verdict": "RESEARCH_ONLY" if valid else "INSUFFICIENT_EVIDENCE",
            "broker_enabled": False,
        }

    def study(
        self, symbols: list[str] | None = None, *, limit: int = 5, top: int = 3,
        strategy: str = "multi_factor", fee_bps: float = 10, slippage_bps: float = 5,
        freeze: bool = False,
    ) -> dict[str, Any]:
        """Evaluate the declared universe, independently of today's candidate ranking."""
        started = time.monotonic()
        strategy = strategy.lower()
        config = self._study_config(strategy, fee_bps, slippage_bps)
        service = self._for_selector(strategy)
        if service is not self:
            return service.study(symbols, limit=limit, top=top, strategy=strategy, fee_bps=fee_bps,
                                 slippage_bps=slippage_bps, freeze=freeze)
        if not 1 <= top <= 5 or not 1 <= limit <= 10:
            raise ValueError("study requires top 1..5 and limit 1..10")
        if symbols is not None:
            symbols = normalize_symbols(symbols)
            if not 1 <= len(symbols) <= 10:
                raise ValueError("study requires 1..10 distinct tickers")
        scan = self.scan(universe_limit=limit, top=top, symbols=symbols, persist=False,
                         evaluate=False, history_days=750)
        if self.progress:
            self.progress.check()
            self.progress.update("Evaluating signals, costs and risk")
        universe = scan.universe_symbols
        batches = self._study_batches(scan)
        decisions = self.research_engine.research(
            scan.research_queue, batches=batches, cutoff=scan.cutoff,
        )
        evaluation = self._replay(universe, batches, scan.cutoff, strategy, config, True, False, started)
        analytics = evaluation.get("result", {})
        ledger = analytics.pop("replay", None)
        complete = bool(ledger and decisions and all(d.fused_signal.sources for d in decisions))
        if self.progress:
            self.progress.check()
            self.progress.update("Verifying and saving the study")
        frozen = []
        selection = analytics.get("selection", evaluation.get("selection"))
        selection_forward = None
        if strategy in SELECTORS:
            selection_forward = {"status": "NOT_FROZEN", "return": None}
            if freeze:
                if scan.acceptance == "REAL_DATA" and complete and selection and selection["weights"]:
                    try:
                        selection_forward = freeze_basket(
                            selection["weights"], universe, batches, scan.cutoff,
                            utc_now(), fee_bps, slippage_bps,
                        )
                    except (KeyError, ValueError):
                        selection_forward["reason"] = "INVALID_FORWARD_INPUTS"
                else:
                    selection_forward["reason"] = "REQUIRES_REAL_COMPLETE_RANKED_STUDY"
        elif freeze and scan.acceptance == "REAL_DATA" and complete:
            store = ForwardPaperStore(self.home / "paper")
            for decision in decisions:
                signal = decision.fused_signal
                if signal.direction.value not in {"BULLISH", "BEARISH"} or signal.conflicts:
                    continue
                bar = batches[decision.symbol].bars[-1]
                frozen.append(store.freeze_signal(
                    symbol=decision.symbol, price_reference=bar.close, issued_at=utc_now(),
                    as_of=bar.observed_at, signal_direction=signal.direction.value,
                    source_hash=hashlib.sha256(decision.model_dump_json().encode()).hexdigest(),
                    model_version=f"alphamosaic-{__version__}", entry_conditions={"run_id": scan.run_id},
                    fees_assumption={"fee_bps": fee_bps, "slippage_bps": slippage_bps},
                )["signal_id"])
        scan = scan.model_copy(update={"assessment": {**scan.assessment, "REPORT_VERIFICATION": "PASSED"}})
        study = {
            "run_id": scan.run_id, "cutoff": scan.cutoff.isoformat(),
            "status": "COMPLETED" if complete else "DEGRADED" if scan.candidates else "EMPTY",
            "acceptance": scan.acceptance if any(b.bars for b in batches.values()) else "MISSING", "scan_status": scan.status.value,
            "parameters": {"strategy": strategy, "fee_bps": fee_bps, "slippage_bps": slippage_bps,
                           "history_days": 750, "selection": "PRE_RANKING_UNIVERSE"},
            "universe": universe, "source": scan.universe_source, "exclusions": scan.exclusions,
            "benchmark_validity": scan.benchmark_validity,
            "ranking": [row.model_dump(mode="json", exclude={"factor_evidence"}) for row in scan.candidates],
            "research": [row.model_dump(mode="json") for row in decisions],
            "portfolio": portfolio_snapshot({s: batches[s] for s in universe}, scan.cutoff),
            "strategy": evaluation, "frozen_signal_ids": frozen, "freeze_requested": freeze,
            **({"selection": selection, "selection_forward": selection_forward}
               if strategy in SELECTORS else {}),
            "broker_enabled": False, "alpha_status": "NO_DEMONSTRATED_ALPHA",
            "warnings": scan.warnings, "version": __version__,
        }
        self.store.save(scan, study=study, ledger=ledger)
        return self.store.study(scan.run_id)

    def research_note(
        self, run_id: str, thesis: str, countercase: str, invalidation: str, citations: list[str],
    ) -> dict[str, Any]:
        from alphamosaic.reporting.notebook import save_note

        try:
            snapshot = self._agent_snapshot(run_id)
            if snapshot is None:
                return {"status": "MISSING"}
            return save_note(self.home / "host-notes.sqlite", snapshot[0], thesis,
                             countercase, invalidation, citations)
        except (OSError, ValueError, TypeError, KeyError, sqlite3.Error) as error:
            return {"status": "FAILED", "diagnostics": [type(error).__name__]}

    def research_recall(self, run_id: str | None = None, offset: int = 0) -> dict[str, Any]:
        from alphamosaic.reporting.notebook import read_notes, recent

        if not 0 <= offset <= 1_000_000 or (run_id is None and offset):
            return {"status": "INVALID_INPUT"}
        try:
            if run_id is None:
                result = recent(self.store, self._agent_snapshot)
                if (self.home / "archive-studies").is_dir():
                    result["archive_runs"] = self.archive_runs()[:8]
                return result
            snapshot = self._agent_snapshot(run_id)
            if snapshot is None:
                return {"status": "MISSING"}
            return read_notes(self.home / "host-notes.sqlite", snapshot[0], offset)
        except (OSError, ValueError, TypeError, KeyError, sqlite3.Error) as error:
            return {"status": "FAILED", "diagnostics": [type(error).__name__]}

    def study_report(self, run_id: str) -> dict[str, Any]:
        return self.store.study(run_id)

    def _study_kind(self, run_id: str) -> str | None:
        from alphamosaic.common.paths import contained_child

        market = contained_child(self.home / "reports", run_id)
        archive = contained_child(self.home / "archive-studies", run_id)
        if market.exists() and archive.exists():
            raise ValueError("Ambiguous run ID")
        if market.is_dir():
            return "MARKET"
        return "ARCHIVE" if archive.is_dir() else None

    def _verified_market(self, run_id: str) -> tuple[dict, ScanReport]:
        from alphamosaic.core.verified_studies import validate_ledger

        study, scan, ledger = self.store.study_snapshot(run_id)
        validate_ledger(study, ledger, scan)
        return study, scan

    def _agent_snapshot(self, run_id: str) -> tuple[dict[str, Any], ScanReport] | None:
        """Verify and project the same bytes, without reopening a second copy by ID."""
        from alphamosaic.core.verified_studies import market_receipt

        if not re.fullmatch("[a-f0-9]{32}", run_id):
            raise ValueError("invalid run id")
        if self._study_kind(run_id) != "MARKET":
            return None
        try:
            study, scan = self._verified_market(run_id)
            market_receipt(study, scan)
        except (ArithmeticError, AttributeError, IndexError) as exc:
            raise ValueError("invalid market study") from exc
        return study, scan

    def verify_study(self, run_id: str) -> dict[str, Any]:
        """Check a complete run locally. Integrity establishes neither custody nor alpha."""
        from alphamosaic.core.verified_studies import archive_receipt, market_receipt

        base = {"broker_enabled": False, "alpha_status": "NO_DEMONSTRATED_ALPHA"}
        if not re.fullmatch("[a-f0-9]{32}", run_id):
            return {**base, "status": "INVALID_INPUT"}
        base["run_id"] = run_id
        try:
            kind = self._study_kind(run_id)
            if kind is None:
                return {**base, "status": "MISSING", "diagnostics": ["NO_REPORT"]}
            if kind == "ARCHIVE":
                record = archive_receipt(self.archive_report(run_id, audit=True))
            else:
                study, scan = self._verified_market(run_id)
                record = market_receipt(study, scan)
            return {**base, "status": "READY", **record}
        except (OSError, KeyError, ValueError, TypeError, IndexError, ArithmeticError, AttributeError):
            return {**base, "status": "DEGRADED", "diagnostics": ["REPORT_VERIFICATION_FAILED"]}

    def compare_studies(self, run_ids: list[str]) -> dict[str, Any]:
        """Display differences only for matched, complete, integrity-checked evidence."""
        from alphamosaic.core.verified_studies import compare

        if (not 2 <= len(run_ids) <= 5 or len(set(run_ids)) != len(run_ids)
                or not all(re.fullmatch("[a-f0-9]{32}", key) for key in run_ids)):
            return {"status": "INVALID_INPUT", "broker_enabled": False}
        return compare([self.verify_study(key) for key in run_ids])

    def register_study_dataset(self, run_id: str) -> dict[str, Any]:
        """Create a content-addressed, price-only research dataset from a local study."""
        from alphamosaic.common.paths import unredirected
        from alphamosaic.core.verified_studies import price_dataset
        from alphamosaic.data.datasets import DatasetQualityError, QualityPolicy, content_hash

        base: dict[str, Any] = {"broker_enabled": False, "alpha_status": "NO_DEMONSTRATED_ALPHA"}
        if not re.fullmatch("[a-f0-9]{32}", run_id):
            return {**base, "status": "INVALID_INPUT"}
        base["run_id"] = run_id
        try:
            kind = self._study_kind(run_id)
            if kind != "MARKET":
                return {**base, "status": "MISSING" if not kind else "INVALID_INPUT",
                        "diagnostics": ["MARKET_STUDY_REQUIRED"]}
            study, scan = self._verified_market(run_id)
            data = price_dataset(study, scan, self._study_batches(scan))
            unredirected(self.home / "datasets")
            manifest = self.experiment_runner().datasets.save(
                # Different studies may transfer identical prices. Keep per-run evidence on
                # the receipt, never attach a particular study to a shared content ID.
                data, {"scope": "STUDY_PRICES_AND_SPY_ONLY"}, policy=QualityPolicy.WARN,
            )
            return {
                **base, "status": "READY", "acceptance": study["acceptance"],
                "dataset_id": manifest["dataset_id"], "mode": data.mode,
                "source_digest": content_hash(scan.source_batches),
                "cutoff": manifest["cutoff"], "symbols": scan.universe_symbols,
                "benchmark": "SPY", "diagnostics": manifest["quality_report"]["flags"],
                "scope": "STUDY_PRICES_AND_SPY_ONLY", "evidence_refs": ["report.json#/report/source_batches"],
            }
        except DatasetQualityError as exc:
            return {**base, "status": "BLOCKED", "diagnostics": exc.report["flags"]}
        except (OSError, KeyError, TypeError, IndexError, ArithmeticError, ValueError, AttributeError):
            return {**base, "status": "BLOCKED", "diagnostics": ["INVALID_OR_INCOMPLETE_STUDY_DATASET"]}

    @staticmethod
    def study_strategies() -> set[str]:
        return {item["name"] for item in StrategyRegistry().list()} - {
            "quality", "value", "signal_consensus", "ai_rating",
        }

    @staticmethod
    def _study_config(strategy: str, fee_bps: float, slippage_bps: float) -> ReplayConfig:
        if strategy not in ApplicationService.study_strategies():
            raise ValueError("study requires a registered study strategy")
        return ReplayConfig(
            fee_bps=fee_bps, slippage_bps=slippage_bps,
            decision_frequency="WEEKLY" if strategy.startswith("weekly_") else "DAILY",
        )

    @staticmethod
    def _study_batches(scan: ScanReport) -> dict[str, DataBatch]:
        batches = {}
        for symbol, raw in scan.source_batches.items():
            try:
                batches[symbol] = DataBatch.model_validate(raw)
            except ValueError:
                if symbol not in scan.exclusions and symbol not in ("SPY", "QQQM"):
                    raise
                batches[symbol] = DataBatch(status=Status.INVALID_DATA, evidence=[])
        verify(scan)
        return batches

    def _study_scan(self, study: dict[str, Any]) -> ScanReport:
        report = self.store.get(study["run_id"])
        if (report is None or report.cutoff.isoformat() != study["cutoff"]
                or report.universe_symbols != study["universe"]):
            raise ValueError("inconsistent scan and study snapshot")
        return report

    def research_scenario(
        self, run_id: str, strategy: str | None = None, fee_bps: float | None = None,
        slippage_bps: float | None = None,
    ) -> dict[str, Any]:
        """Run a local counterfactual against the original universe without persisting any new signals."""
        from alphamosaic.core.agent_evidence import scenario_comparison

        if strategy is not None:
            strategy = strategy.lower()
        if ((strategy is not None and strategy not in self.study_strategies())
                or any(value is not None and not 0 <= value <= 1000 for value in (fee_bps, slippage_bps))):
            return {"status": "INVALID_INPUT", "diagnostics": ["study strategy and 0..1000 bps required"]}
        snapshot = self._agent_snapshot(run_id)
        if snapshot is None:
            return {"status": "MISSING", "run_id": run_id, "diagnostics": ["NO_REPORT"], "broker_enabled": False}
        study, scan = snapshot
        batches = self._study_batches(scan)
        original = study["parameters"]
        updated = {
            **original,
            "strategy": original["strategy"] if strategy is None else strategy,
            "fee_bps": original["fee_bps"] if fee_bps is None else fee_bps,
            "slippage_bps": original["slippage_bps"] if slippage_bps is None else slippage_bps,
        }

        def replay(params: dict[str, Any]) -> dict[str, Any]:
            config = self._study_config(params["strategy"], params["fee_bps"], params["slippage_bps"])
            evaluation = self._replay(scan.universe_symbols, batches, scan.cutoff, params["strategy"],
                                      config, True, False, time.monotonic())
            evaluation.get("result", {}).pop("replay", None)
            return evaluation

        baseline = study["strategy"] if study.get("version") == __version__ else replay(original)
        alternative = replay(updated)
        return scenario_comparison(study, baseline, alternative, updated, __version__)

    def agent_study(
        self, symbols: list[str] | None, *, limit: int, top: int, extended: bool,
        freeze: bool, strategy: str, fee_bps: float, slippage_bps: float,
        progress: StudyProgress | None = None,
    ) -> dict[str, Any]:
        """Keep job receipts small. The complete study is held by the verified report store."""
        service = self
        if (extended or progress) and not self._provider_injected:
            service = ApplicationService(home=self.home, extended=extended, progress=progress)
        result = service.study(
            symbols, limit=limit, top=top, freeze=freeze, strategy=strategy,
            fee_bps=fee_bps, slippage_bps=slippage_bps,
        )
        return {key: result[key] for key in ("status", "run_id", "acceptance", "cutoff")}

    def selection_forward(self, run_id: str, followup_run_id: str | None = None) -> dict[str, Any]:
        """Read two immutable snapshots, never advance an account or request new prices."""
        base = {"section": "forward", "run_id": run_id, "return": None,
                "broker_enabled": False, "alpha_status": "NO_DEMONSTRATED_ALPHA"}
        try:
            anchor = self._agent_snapshot(run_id)
            later = self._agent_snapshot(followup_run_id) if followup_run_id is not None else None
            if anchor is None or (followup_run_id is not None and later is None):
                return {**base, "status": "MISSING"}
            original = self._study_batches(anchor[1])
            updated = self._study_batches(later[1]) if later else None
            return check_basket(anchor[0], original, later[0] if later else None, updated)
        except (OSError, ValueError, TypeError, KeyError, IndexError, OverflowError):
            return {**base, "status": "BLOCKED", "diagnostics": ["INVALID_OR_INCOMPATIBLE_STUDIES"]}

    def research_evidence(
        self, run_id: str, section: str = "overview", symbol: str | None = None,
    ) -> dict[str, Any]:
        """Project a section only after checking every file in the matching study bundle."""
        from alphamosaic.core.agent_evidence import project_evidence

        if section == "forward" and symbol is None:
            return self.selection_forward(run_id)
        snapshot = self._agent_snapshot(run_id)
        if snapshot is None:
            return {"status": "MISSING", "run_id": run_id, "section": section,
                    "diagnostics": ["NO_REPORT"], "broker_enabled": False}
        study, report = snapshot
        return project_evidence(study, section, symbol, report)

    def latest_report(self) -> dict[str, Any]:
        report = self.store.latest()
        return (
            report.model_dump(mode="json", exclude={"source_batches", "runtime_manifest"})
            if report
            else {"status": "NO_REPORT", "broker_enabled": False}
        )

    def ranking(self, run_id: str | None = None) -> dict[str, Any]:
        report = self.store.get(run_id) if run_id is not None else self.store.latest()
        return (
            {
                "status": report.status.value,
                "run_id": report.run_id,
                "cutoff": report.cutoff.isoformat(),
                "candidates": [item.model_dump(mode="json") for item in report.candidates],
                "assessment": report.assessment,
                "benchmark_validity": report.benchmark_validity,
            }
            if report
            else {"status": "NO_REPORT", "candidates": []}
        )
