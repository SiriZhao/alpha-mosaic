"""The single application orchestration boundary used by CLI and MCP."""

import json
import os
import platform
import threading
import time
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any
from uuid import uuid4

from alphamosaic import __version__
from alphamosaic.backtesting.diagnostic import trend_diagnostic
from alphamosaic.backtesting.models import ReplayConfig, ReplayDataset
from alphamosaic.backtesting.replay import PaperReplayEngine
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
from alphamosaic.data.validation import completed_session, market_state, validate_batch
from alphamosaic.evaluation.engine_comparison import compare_engine_paths
from alphamosaic.evaluation.registry import EvaluationEvidence, EvaluationRegistry
from alphamosaic.evaluation.validation import experiment, summarize, walk_forward
from alphamosaic.integrations.frameworks import FrameworkIntegrationMatrix
from alphamosaic.integrations.lean import LeanAdapter
from alphamosaic.integrations.registry import IntegrationRegistry
from alphamosaic.portfolio.forward import ForwardPaperStore
from alphamosaic.portfolio.risk import assess_risk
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
    def __init__(self, home: Path | None = None, provider: DataProvider | None = None):
        self.home = (home or Path(os.environ.get("ALPHAMOSAIC_HOME", "runtime"))).resolve()
        self.provider = provider or OpenBBDataProvider(self.home)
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
        return self.research_workflow().status(plan_id)

    def research_plans(self) -> list[dict[str, Any]]:
        return self.research_workflow().store.list()

    def research_plan_report(self, plan_id: str) -> dict[str, Any]:
        return self.research_workflow().report(plan_id)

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
        return self.experiment_runner().datasets.list()

    def research_strategies(self) -> list[dict[str, Any]]:
        return StrategyRegistry().list()

    def research_experiment(self, config: dict[str, Any]) -> dict[str, Any]:
        from alphamosaic.experiments.runner import ExperimentConfig
        return self.experiment_runner().run(ExperimentConfig.model_validate(config))

    def research_experiments(self) -> list[dict[str, Any]]:
        return self.experiment_runner().store.list()

    def research_result(self, experiment_id: str) -> dict[str, Any]:
        return self.experiment_runner().store.load(experiment_id)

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
            "providers": self.providers(),
            "integrations": self.integrations(),
        }

    def providers(self) -> list[dict[str, Any]]:
        from alphamosaic.providers.sec_edgar import SecEdgarAdapter
        return [self.provider.health().model_dump(mode="json"), SecEdgarAdapter(self.home / "sec-cache").health().model_dump(mode="json")]

    def discover_opportunities(
        self, mode: str = "FAST", universe_limit: int = 30, top: int = 10, deep: int = 3,
        pool: str = "BROAD_LIQUIDITY", symbols: list[str] | None = None, resume: bool = False,
    ) -> dict[str, Any]:
        report = self.opportunity_pipeline.run(mode, universe_limit, top, deep, UniversePool(pool), symbols, resume)
        return report.model_dump(mode="json")

    def provider_health(self) -> dict[str, Any]:
        return {
            "status": "READY" if self.provider.health().status == Status.OK else "DEGRADED",
            "providers": self.providers(),
        }

    def integrations(self) -> list[dict[str, Any]]:
        return [item.model_dump(mode="json") for item in IntegrationRegistry().records()]

    def tradingagents_adapter(self) -> Any:
        """Return the single configured TradingAgents v1.0.1 adapter."""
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
        with self.lock:
            return [
                item.model_dump(mode="json")
                for item in self.research_engine.research(symbols, profile)
            ]

    def compare(self, symbols: list[str]) -> dict[str, Any]:
        if not 2 <= len(symbols) <= 10:
            raise ValueError("compare requires 2..10 symbols")
        snapshots = [self.analyze(symbol) for symbol in dict.fromkeys(symbols)]
        return {
            "status": "READY" if any(item["status"] == "OK" for item in snapshots) else "DEGRADED",
            "symbols": snapshots,
        }

    def research_portfolio(self, symbols: list[str], profile: str = "FAST") -> dict[str, Any]:
        if not 1 <= len(symbols) <= 5:
            raise ValueError("portfolio research requires 1..5 symbols")
        decisions = self.research(symbols, profile)
        return {
            "status": "READY" if decisions else "DEGRADED",
            "broker_enabled": False,
            "decisions": decisions,
        }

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
        if strategy.lower() not in {i["name"] for i in StrategyRegistry().list()}:
            return {"status": "BLOCKED", "diagnostics": ["unknown baseline strategy"]}
        if strategy.lower() in {"quality", "value", "ai_rating", "signal_consensus"}:
            return {
                "status": "BLOCKED",
                "diagnostics": ["MISSING_LICENSED_VERIFIED_PIT_SIGNAL_SERIES"],
            }
        config = ReplayConfig(fee_bps=fee_bps, slippage_bps=slippage_bps)
        symbols = normalize_symbols(symbol.split(","))
        if not 1 <= len(symbols) <= 10:
            raise ValueError("backtest requires 1..10 explicit symbols")
        end = completed_session(utc_now())
        start = end - timedelta(days=750)
        requested = list(dict.fromkeys([*symbols, "SPY", "QQQM"]))
        with ThreadPoolExecutor(max_workers=3) as executor:
            batches = dict(
                zip(
                    requested,
                    executor.map(lambda s: self.provider.history(s, start, end), requested),
                    strict=True,
                )
            )
        failures = {
            s: b.status.value
            for s, b in batches.items()
            if b.status != Status.OK or b.identity is None or len(b.bars) < 65
        }
        if any(s in failures for s in symbols):
            return {
                "status": "DEGRADED",
                "diagnostics": ["REQUESTED_HISTORY_UNAVAILABLE"],
                "provider_failures": failures,
            }
        valid_batches = {s: batches[s] for s in symbols if batches[s].identity is not None}
        data = ReplayDataset(
            bars={s: item.bars for s, item in valid_batches.items()},
            identities={
                s: item.identity for s, item in valid_batches.items() if item.identity is not None
            },
            cutoff=utc_now(),
            mode="RECONSTRUCTED_DIAGNOSTIC",
        )
        benchmarks = {s: batches[s].bars for s in ("SPY", "QQQM") if s not in failures}
        try:
            replay = PaperReplayEngine().run(
                data, StrategyRegistry().get(strategy.lower()), strategy.lower(), config
            )
            summary = summarize(replay, benchmarks)
            result = {"replay": replay.model_dump(mode="json"), **summary}
            if out_of_sample:
                result["walk_forward"] = walk_forward(data, config, strategy.lower())
            if compare_analytics:
                result["framework_comparison"] = compare_engine_paths(data, strategy.lower(), config)
        except ImportError:
            return {
                "status": "NOT_CONFIGURED",
                "diagnostics": ["QUANTSTATS_OPTIONAL_EXTRA_REQUIRED"],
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
            "result": result,
            "evaluation_state": EvaluationRegistry().evaluate(evidence),
            "provider_failures": failures,
            "elapsed_seconds": time.monotonic() - started,
            "diagnostics": replay.diagnostics,
            "alpha_status": "NO_DEMONSTRATED_ALPHA",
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
        return {"symbol": symbol, **store.status(), "outcomes": store.outcomes()}

    def evaluate_forward(self, signal_id: str) -> dict[str, Any]:
        """Append a real provider observation batch to one frozen paper signal."""
        store = ForwardPaperStore(self.home / "paper")
        signal = next((item for item in store.signals() if item["signal_id"] == signal_id), None)
        if signal is None:
            return {"status": "NOT_CONFIGURED", "signal_id": signal_id, "diagnostics": ["unknown frozen signal"], "broker_enabled": False}
        cutoff = utc_now()
        start = date.fromisoformat(signal["as_of"][:10]) + timedelta(days=1)
        end = cutoff.date()
        batch = self.provider.history(signal["symbol"], start, end)
        benchmark_batch = self.provider.history(signal["benchmark"], start, end)
        if batch.status != Status.OK or benchmark_batch.status != Status.OK or not batch.bars or not benchmark_batch.bars:
            return {
                "status": "DEGRADED",
                "signal_id": signal_id,
                "diagnostics": [f"price provider: {batch.status.value}", f"benchmark provider: {benchmark_batch.status.value}"],
                "broker_enabled": False,
            }
        outcomes = store.evaluate(signal_id, batch.bars, benchmark_batch.bars, cutoff=cutoff)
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

    def scan(
        self,
        universe_limit: int = 30,
        top: int = 10,
        symbols: list[str] | None = None,
        universe: Universe | None = None,
        persist: bool = True,
        evaluate: bool = True,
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
            start = end - timedelta(days=190)
            requested = (
                list(dict.fromkeys([*selected.symbols, "SPY", "QQQM"])) if selected.symbols else []
            )
            # At most three bounded read-only workers; no retries or provider substitution.
            def fetch_history(symbol: str) -> DataBatch:
                requested_at = utc_now()
                try:
                    return self.provider.history(symbol, start, end)
                except (OSError, RuntimeError, ValueError) as exc:
                    finished = utc_now()
                    status = Status.TIMEOUT if isinstance(exc, TimeoutError) else Status.NETWORK_ERROR
                    evidence = ProviderEvidence(
                        symbol=symbol, source=self.provider.health().name,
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
                "News, AI multi-agent verdicts and forward performance not connected",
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
            quality = {item.data_quality for item in candidates}
            if DataQuality.FIXTURE in quality and len(quality) > 1:
                raise ValueError("real and fixture candidates cannot be mixed")
            if len(candidates) < 10:
                warnings.append(
                    f"Only {len(candidates)} candidates qualified; no synthetic padding"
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
                eligible_count=eligible,
                candidates=candidates,
                research_queue=ResearchQueue().build(candidates),
                decisions=decisions,
                evidence=evidence,
                exclusions=exclusions,
                evaluation=evaluation,
                acceptance="FIXTURE" if quality == {DataQuality.FIXTURE} else "REAL_DATA",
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
        batch = self.provider.history(normalized[0], end - timedelta(days=190), end)
        flags = validate_batch(batch.identity, batch.bars, utc_now())
        return {
            "symbol": normalized[0],
            "status": batch.status.value,
            "identity": batch.identity.model_dump(mode="json") if batch.identity else None,
            "snapshot": batch.bars[-1].model_dump(mode="json") if batch.bars else None,
            "fundamentals": batch.fundamentals.model_dump(mode="json")
            if batch.fundamentals
            else None,
            "evidence": [item.model_dump(mode="json") for item in batch.evidence],
            "flags": flags,
            "verdict": "INSUFFICIENT_EVIDENCE",
            "broker_enabled": False,
        }

    def latest_report(self) -> dict[str, Any]:
        report = self.store.latest()
        return (
            report.model_dump(mode="json")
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
