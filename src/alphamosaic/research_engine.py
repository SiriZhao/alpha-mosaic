"""Research from one validated snapshot with optional, time-bounded enrichments."""

import hashlib
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import cast

import httpx

from alphamosaic.core.contracts import (
    CompanyFundamentals,
    DanelfinScoreObservation,
    DataBatch,
    DataQuality,
    FusionSignal,
    ResearchDecision,
    ResearchOutcome,
    SignalDirection,
    Status,
    utc_now,
)
from alphamosaic.data.validation import completed_session, validate_batch
from alphamosaic.factors.engine import FactorEngine
from alphamosaic.integrations.danelfin import DanelfinAdapter
from alphamosaic.integrations.tradingagents import PROFILES, Profile, TradingAgentsAdapter
from alphamosaic.portfolio.risk import assess_risk
from alphamosaic.providers.protocol import DataProvider
from alphamosaic.providers.sec_edgar import SecEdgarAdapter
from alphamosaic.signals_fusion import SignalFusionEngine


def _valid_fundamentals(symbol: str, facts: CompanyFundamentals | None, at: datetime) -> bool:
    return bool(
        facts and facts.symbol == symbol and facts.currency == "USD"
        and facts.known_at <= at and facts.observed_at <= at and facts.as_of <= at
        and (facts.fiscal_period is None or facts.fiscal_period <= at.date())
        and all(f.known_at.utcoffset() is not None and f.known_at <= at and f.period_end <= at.date()
                for f in facts.field_evidence.values())
    )


class ResearchEngine:
    def __init__(self, provider: DataProvider, home: Path):
        self.provider = provider
        self.tradingagents = TradingAgentsAdapter(home)
        self.danelfin = DanelfinAdapter()
        self.sec = SecEdgarAdapter(home / "sec-cache")

    @staticmethod
    def _technical_signal(symbol: str, batch: DataBatch, factors: dict[str, float | None]) -> FusionSignal:
        momentum = factors["momentum_63d"]
        direction = SignalDirection.INSUFFICIENT_EVIDENCE
        if momentum is not None:
            direction = (SignalDirection.BULLISH if momentum > 0 else
                         SignalDirection.BEARISH if momentum < 0 else SignalDirection.NEUTRAL)
        rationale = []
        for key, title in (
            ("momentum_63d", "63-session momentum"),
            ("trend_20_60", "20/60-session trend"),
            ("relative_strength_spy_63d", "63-session relative return vs SPY"),
        ):
            value = factors.get(key)
            if value is not None:
                rationale.append(f"{title} {value:.2%}")
        last = batch.bars[-1]
        fingerprint = hashlib.sha256(
            "\n".join(f"{bar.session}|{bar.close}|{bar.source}|{bar.adjustment_policy}" for bar in batch.bars).encode()
        ).hexdigest()
        return FusionSignal(
            source=f"AlphaMosaic deterministic factors ({last.source})",
            symbol=symbol, direction=direction,
            strength=min(abs(momentum), 1.0) if momentum is not None else None,
            reliability=0.5, horizon="weeks-to-months", data_quality=last.data_quality,
            evidence_ids=[f"{symbol}:ohlcv:{fingerprint}"],
            dependency_keys=[f"ohlcv:{symbol}:{last.session}"],
            observed_at=last.observed_at,
            known_at=max(bar.known_at for bar in batch.bars),
            rationale=rationale,
        )

    @staticmethod
    def _fundamental_signal(symbol: str, facts: CompanyFundamentals) -> FusionSignal | None:
        measures = [v for v in (facts.net_income, facts.return_on_equity) if v is not None]
        if not measures:
            return None
        positive = all(v > 0 for v in measures)
        return FusionSignal(
            source=facts.source, symbol=symbol,
            direction=SignalDirection.BULLISH if positive else SignalDirection.NEUTRAL,
            strength=0.5 if positive else 0.0, reliability=0.35,
            horizon="quarters", data_quality=facts.data_quality,
            evidence_ids=[f"{symbol}:fundamentals:{facts.known_at.isoformat()}"],
            observed_at=facts.observed_at, known_at=facts.known_at,
            rationale=[
                "Positive reported income/ROE" if positive else "Reported income/ROE not consistently positive",
                *[f"Missing: {field}" for field in facts.missing_fields],
            ],
        )

    def _sec_facts(self, symbol: str, outcomes: list[ResearchOutcome]) -> CompanyFundamentals | None:
        requested = utc_now()
        diagnostics = []
        try:
            facts = self.sec.fundamentals(symbol, requested)
            if facts is not None and not _valid_fundamentals(symbol, facts, utc_now()):
                facts = None
                diagnostics.append("SEC identity or chronology failed validation")
            status = Status.OK if facts is not None else Status.EMPTY
            if facts is None:
                diagnostics.append("no eligible annual SEC facts at cutoff")
        except (httpx.HTTPError, OSError, RuntimeError, ValueError) as exc:
            facts = None
            status = Status.NETWORK_ERROR
            diagnostics.append(f"SEC request failed: {type(exc).__name__}")
        outcomes.append(ResearchOutcome(
            symbol=symbol, status=status, source="SEC EDGAR XBRL", diagnostics=diagnostics,
            requested_at=requested, completed_at=utc_now(),
        ))
        return facts

    def _optional_signals(self, symbol: str, profile: Profile, outcomes: list[ResearchOutcome]) -> list[FusionSignal]:
        signals = []
        agent = self.tradingagents.research(symbol, profile)
        outcomes.append(agent)
        if agent.status == Status.OK and agent.verdict and agent.verdict.symbol == symbol:
            signals.append(FusionSignal(
                source=agent.source, symbol=symbol, direction=SignalDirection(agent.verdict.verdict),
                strength=None, reliability=0.25, horizon=agent.verdict.time_horizon,
                data_quality=DataQuality.MODEL_INFERENCE,
                evidence_ids=[f"{symbol}:tradingagents:{agent.completed_at.isoformat()}"],
                observed_at=agent.completed_at, known_at=agent.completed_at,
                rationale=agent.verdict.rationale[:2],
            ))
        requested = utc_now()
        score = self.danelfin.score_sync(symbol)
        status = Status(str(score.get("status", Status.INVALID_DATA.value)))
        diagnostics = [str(item) for item in score.get("diagnostics", [])]
        observation = None
        if status == Status.OK:
            try:
                candidate = DanelfinScoreObservation.model_validate(score.get("observation"))
                signal = FusionSignal.model_validate(score.get("signal"))
                if candidate.symbol != symbol or signal.symbol != symbol or not candidate.identity_match:
                    raise ValueError("Danelfin identity mismatch")
                if candidate.valid_until < utc_now():
                    status = Status.STALE
                    diagnostics.append("Danelfin score expired before research")
                else:
                    signals.append(signal)
                    observation = candidate
            except ValueError:
                status = Status.INVALID_DATA
                diagnostics.append("Danelfin score failed validation")
        outcomes.append(ResearchOutcome(
            symbol=symbol, status=status, source="Danelfin MCP",
            metadata={"observation_validated": observation is not None,
                      "capability": observation.capability if observation else None,
                      "score_date": observation.score_date.isoformat() if observation else None},
            observation=observation, diagnostics=diagnostics, requested_at=requested, completed_at=utc_now(),
        ))
        return signals

    def research(
        self, symbols: list[str], profile: str = "FAST", *,
        batches: Mapping[str, DataBatch] | None = None,
        benchmark: DataBatch | None = None,
        cutoff: datetime | None = None,
        end_session: date | None = None,
    ) -> list[ResearchDecision]:
        if not symbols:
            return []
        if len(symbols) > 5:
            raise ValueError("deep research is limited to five candidates per run")
        profile = profile.upper()
        if profile not in PROFILES:
            raise ValueError("profile must be FAST, BALANCED or DEEP")
        if cutoff is not None and cutoff.utcoffset() is None:
            raise ValueError("aware cutoff required")
        requested = utc_now()
        unique = list(dict.fromkeys(symbols))
        if batches is None:
            end = end_session or completed_session((cutoff or requested).astimezone(UTC))
            start = end - timedelta(days=190)
            batches = {symbol: self.provider.history(symbol, start, end) for symbol in unique}
            if benchmark is None:
                benchmark = batches.get("SPY") or self.provider.history("SPY", start, end)
        else:
            benchmark = benchmark or batches.get("SPY")
        at = (cutoff or utc_now()).astimezone(UTC)
        reference = (
            benchmark.bars if benchmark and benchmark.status == Status.OK and benchmark.identity
            and benchmark.identity.symbol == "SPY"
            and not validate_batch(benchmark.identity, benchmark.bars, at, purpose="PRICE_BENCHMARK", end_session=end_session)
            else []
        )
        decisions: list[ResearchDecision] = []
        for symbol in unique:
            batch = batches.get(symbol) or DataBatch(status=Status.EMPTY, evidence=[])
            flags = validate_batch(batch.identity, batch.bars, at, purpose="PRICE_FACTORS", end_session=end_session)
            if batch.status != Status.OK:
                flags.append(batch.status.value)
            if batch.identity and batch.identity.symbol != symbol:
                flags.append("REQUESTED_SYMBOL_MISMATCH")
            if any(b.data_quality in {DataQuality.MODEL_INFERENCE, DataQuality.MISSING} for b in batch.bars):
                flags.append("NOT_MARKET_OBSERVATIONS")
            if any(b.known_at < b.observed_at or b.adjustment_policy == "NOT_APPLICABLE" for b in batch.bars):
                flags.append("INVALID_PRICE_EVIDENCE")
            evidence = batch.evidence[-1] if batch.evidence else None
            diagnostics = [*flags, *(evidence.diagnostics if evidence else [])]
            signals: list[FusionSignal] = []
            factors: dict[str, float | None] = {}
            risk: list[str] = []
            outcomes: list[ResearchOutcome] = []
            facts = None
            technical = None
            if not flags:
                last = batch.bars[-1]
                allow_optional = profile != "FAST" and cutoff is None and end_session is None and last.data_quality != DataQuality.FIXTURE
                if _valid_fundamentals(symbol, batch.fundamentals, at):
                    facts = batch.fundamentals
                elif batch.fundamentals is not None:
                    diagnostics.append("Fundamental identity or chronology failed validation")
                if facts is None and allow_optional and self.sec.health().status == Status.OK:
                    facts = self._sec_facts(symbol, outcomes)
                if facts and ((facts.data_quality == DataQuality.FIXTURE) != (last.data_quality == DataQuality.FIXTURE)
                              or facts.data_quality in {DataQuality.MISSING, DataQuality.MODEL_INFERENCE}):
                    diagnostics.append("Incompatible fundamental data quality")
                    facts = None
                aligned = reference if reference and reference[-1].data_quality == last.data_quality else []
                calculation_cutoff = at if cutoff is not None else utc_now()
                factors = FactorEngine().calculate(batch.bars, aligned, facts, research_cutoff=calculation_cutoff)
                technical = self._technical_signal(symbol, batch, factors)
                signals.append(technical)
                risk = assess_risk(symbol, factors).flags
                if facts and (fundamental := self._fundamental_signal(symbol, facts)):
                    signals.append(fundamental)
                if allow_optional:
                    signals.extend(self._optional_signals(symbol, cast(Profile, profile), outcomes))
            outcomes.insert(0, ResearchOutcome(
                symbol=symbol, status=batch.status if batch.status != Status.OK else Status.INVALID_DATA if flags else Status.OK,
                source="AlphaMosaic deterministic factors",
                diagnostics=diagnostics,
                requested_at=evidence.requested_at if evidence else requested,
                completed_at=utc_now(),
                metadata={
                    "price_source": batch.bars[-1].source if batch.bars else None,
                    "quality": batch.bars[-1].data_quality.value if batch.bars else DataQuality.MISSING.value,
                    "as_of": at.isoformat(), "sessions": len(batch.bars),
                    "adjustment_policy": batch.bars[-1].adjustment_policy if batch.bars else None,
                    **factors,
                },
            ))
            fused = SignalFusionEngine().fuse(symbol, signals, cutoff)
            review = bool(technical and not risk and "FIXTURE" not in fused.risk_flags)
            is_recent = bool(batch.bars and batch.bars[-1].session == completed_session(requested))
            trend = "; ".join(technical.rationale) if technical else "NOT_AVAILABLE"
            reason = flags or risk or ["Passed history, identity and risk checks"]
            decisions.append(ResearchDecision(
                symbol=symbol, candidate_reason=reason,
                upside_drivers=[r for s in signals if s.direction == SignalDirection.BULLISH for r in s.rationale[:1]],
                fundamental_support=f"Reviewed {facts.source}" if facts else "NOT_AVAILABLE",
                valuation_view=f"P/E {facts.pe_ratio:.2f} ({facts.source})" if facts and facts.pe_ratio is not None else "NOT_AVAILABLE",
                trend_view=trend, catalysts=["No catalyst feed connected"],
                downside_risks=[*flags, *risk, *fused.risk_flags, "Adjustment policy and corporate actions may be incomplete"],
                invalidation_conditions=["New evidence invalidates identity, PIT, or risk checks", "Trend regime changes"],
                action="DEEP_RESEARCH" if review and fused.direction in {SignalDirection.BULLISH, SignalDirection.BEARISH} else "OBSERVE",
                trigger_conditions=["Require fresh, verified price and catalyst evidence before any trade research"],
                entry_reference_price=batch.bars[-1].close if review and end_session is None and is_recent else None,
                holding_horizon=fused.horizon, fused_signal=fused, outcomes=outcomes,
            ))
        return decisions
