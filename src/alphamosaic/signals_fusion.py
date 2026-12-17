"""Evidence-aware signal fusion without probabilistic return claims."""

from datetime import UTC, datetime

from alphamosaic.core.contracts import DataQuality, FusedSignal, FusionSignal, SignalDirection

_OBSERVATIONS = {DataQuality.REAL, DataQuality.HISTORICAL, DataQuality.DELAYED}
_NON_DIRECTIONAL = {SignalDirection.NEUTRAL, SignalDirection.INSUFFICIENT_EVIDENCE}


class SignalFusionEngine:
    def fuse(self, symbol: str, signals: list[FusionSignal], cutoff: datetime | None = None) -> FusedSignal:
        cutoff = cutoff or datetime.now(UTC)
        if cutoff.utcoffset() is None:
            raise ValueError("aware cutoff required")
        valid: list[FusionSignal] = []
        conflicts: list[str] = []
        for signal in signals:
            if signal.symbol != symbol:
                conflicts.append(f"identity mismatch from {signal.source}")
            elif signal.known_at.utcoffset() is None or signal.observed_at.utcoffset() is None:
                conflicts.append(f"missing timezone from {signal.source}")
            elif signal.known_at > cutoff or signal.observed_at > cutoff:
                conflicts.append(f"future information from {signal.source}")
            elif signal.data_quality == DataQuality.MISSING:
                conflicts.append(f"missing evidence from {signal.source}")
            elif not any((signal.evidence_ids, signal.dependency_keys, signal.content_fingerprint, signal.derived_from)):
                conflicts.append(f"unattributed signal from {signal.source}")
            else:
                valid.append(signal)

        # Prefer direct observations over copies even when an agent completed first.
        valid.sort(key=lambda s: (s.data_quality not in _OBSERVATIONS, bool(s.derived_from)))
        deduped: list[FusionSignal] = []
        seen: set[str] = set()
        fingerprints: set[str] = set()
        has_real = any(s.data_quality in _OBSERVATIONS for s in valid)
        for signal in valid:
            if has_real and signal.data_quality == DataQuality.FIXTURE:
                conflicts.append(f"fixture excluded from live research: {signal.source}")
                continue
            if signal.content_fingerprint and signal.content_fingerprint in fingerprints:
                conflicts.append(f"duplicate analysis content from {signal.source}")
                continue
            groups = (
                ("dependent evidence overlap", signal.evidence_ids),
                ("shared underlying dependency", signal.dependency_keys),
                ("repackaged upstream evidence", signal.derived_from),
            )
            for description, ids in groups:
                if overlap := seen.intersection(ids):
                    conflicts.append(f"{description} from {signal.source}: {sorted(overlap)}")
                    break
            else:
                deduped.append(signal)
                for _, ids in groups:
                    seen.update(ids)
                if signal.content_fingerprint:
                    fingerprints.add(signal.content_fingerprint)

        directions = {s.direction for s in deduped if s.direction not in _NON_DIRECTIONAL}
        observed = [s for s in deduped if s.data_quality in _OBSERVATIONS]
        if len(directions) > 1 or SignalDirection.CONFLICTED in directions:
            direction = SignalDirection.CONFLICTED
            conflicts.extend(sorted({item.value for item in directions}))
        elif not directions:
            direction = (SignalDirection.NEUTRAL if any(s.direction == SignalDirection.NEUTRAL for s in deduped)
                         else SignalDirection.INSUFFICIENT_EVIDENCE)
        elif not any(s.direction in directions and s.data_quality != DataQuality.MODEL_INFERENCE for s in deduped):
            direction = SignalDirection.INSUFFICIENT_EVIDENCE
            conflicts.append("model inference lacks independent directional support")
        else:
            direction = next(iter(directions))
        reasons = [f"{s.source}: {reason}" for s in deduped for reason in s.rationale]
        confidence = None
        contributions = [
            item.strength * item.reliability for item in observed
            if item.direction == direction and item.strength is not None and item.reliability is not None
        ]
        if contributions and direction in {SignalDirection.BULLISH, SignalDirection.BEARISH}:
            confidence = round(sum(contributions) / len(contributions), 4)
        if conflicts:
            reasons.append("Review source conflicts and excluded evidence before interpreting the signal")
        risk_flags = ["NO_VALIDATED_ALPHA"]
        if not observed or direction == SignalDirection.INSUFFICIENT_EVIDENCE:
            risk_flags.append("INSUFFICIENT_EVIDENCE")
        if any(s.data_quality == DataQuality.FIXTURE for s in deduped):
            risk_flags.append("FIXTURE")
        if direction == SignalDirection.CONFLICTED:
            risk_flags.append("CONFLICTED")
        return FusedSignal(
            symbol=symbol,
            direction=direction,
            research_confidence=confidence,
            rationale=reasons or ["No time-valid, independently attributable signal"],
            conflicts=conflicts,
            sources=[s.source for s in deduped],
            horizon=next((item.horizon for item in deduped if item.horizon), None),
            risk_flags=risk_flags,
            evidence_ids=[eid for s in deduped for eid in s.evidence_ids],
        )
