"""Version-bound parser for the TradingAgents 1.0.3 event stream."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from alphamosaic.integrations.transport import NDJSONTransport

EVENT_SCHEMA_VERSION = 1
SUPPORTED_FRAMEWORK_VERSION = "1.0.3"
_SENSITIVE_URL = re.compile(
    r"(?i)([?&](?:token|access_token|api_key|apikey|key|code|secret)=)[^&#\s]+"
)


def _safe(value: object) -> object:
    if isinstance(value, str):
        return _SENSITIVE_URL.sub(r"\1[REDACTED]", value)
    if isinstance(value, dict):
        return {str(key): _safe(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_safe(item) for item in value]
    return value


def _timestamp(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(UTC)


@dataclass(frozen=True)
class TradingAgentsEnvelope:
    version: int
    sequence: int
    timestamp: datetime
    session: str
    turn: str | None
    run: str | None
    parent: str | None
    event_type: str
    event: dict[str, Any]
    raw_reference: str


@dataclass(frozen=True)
class TradingAgentsRunResult:
    status: str
    exit_code: int | None
    terminal_event: str | None
    session: str | None
    turn: str | None
    answer: str | None
    sources: tuple[dict[str, Any], ...]
    missing_citations: tuple[str, ...]
    evidence_ids: tuple[str, ...]
    usage: dict[str, int]
    events: tuple[TradingAgentsEnvelope, ...]
    unknown_events: tuple[dict[str, Any], ...]
    diagnostics: tuple[str, ...]
    stderr: str
    raw_output_sha256: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "exit_code": self.exit_code,
            "terminal_event": self.terminal_event,
            "session": self.session,
            "turn": self.turn,
            "answer": self.answer,
            "sources": list(self.sources),
            "missingCitations": list(self.missing_citations),
            "evidence_ids": list(self.evidence_ids),
            "usage": self.usage,
            "events": [
                {
                    "v": item.version,
                    "seq": item.sequence,
                    "ts": item.timestamp.isoformat(),
                    "session": item.session,
                    "turn": item.turn,
                    "run": item.run,
                    "parent": item.parent,
                    "event": item.event,
                    "raw_reference": item.raw_reference,
                }
                for item in self.events
            ],
            "unknown_events": list(self.unknown_events),
            "diagnostics": list(self.diagnostics),
            "stderr": self.stderr,
            "raw_output_sha256": self.raw_output_sha256,
        }


class TradingAgentsEventParser:
    """Incrementally parse official envelopes while retaining unknown events."""

    _KNOWN = {
        "session.started",
        "session.resumed",
        "turn.started",
        "turn.completed",
        "turn.cancelled",
        "turn.failed",
        "agent.started",
        "agent.completed",
        "agent.failed",
        "agent.capped",
        "model.text.delta",
        "model.reasoning.delta",
        "model.step.completed",
        "tool.called",
        "tool.completed",
        "tool.failed",
        "compaction.started",
        "compaction.completed",
        "compaction.failed",
        "question.asked",
        "plan.updated",
        "memory.recalled",
        "memory.written",
        "notice",
        "usage.updated",
    }

    def __init__(self, *, max_event_bytes: int = 1_048_576, max_events: int = 20_000) -> None:
        self.transport = NDJSONTransport(max_event_bytes=max_event_bytes)
        self.max_events = max_events
        self.events: list[TradingAgentsEnvelope] = []
        self.unknown_events: list[dict[str, Any]] = []
        self.diagnostics: list[str] = []
        self.stderr = ""
        self._last_sequence: int | None = None
        self._raw_stdout: list[str] = []

    def feed(self, chunk: str | bytes, *, stream: str = "stdout") -> tuple[TradingAgentsEnvelope, ...]:
        if stream == "stdout":
            self._raw_stdout.append(chunk.decode("utf-8", errors="replace") if isinstance(chunk, bytes) else chunk)
        emitted = []
        for transport_event in self.transport.feed(chunk, stream=stream):
            if stream == "stderr":
                continue
            envelope = self._parse(transport_event.payload, transport_event.raw_reference)
            if envelope is not None:
                emitted.append(envelope)
        if stream == "stderr":
            self.stderr += chunk.decode("utf-8", errors="replace") if isinstance(chunk, bytes) else chunk
        return tuple(emitted)

    def close(self, *, stream: str = "stdout") -> tuple[TradingAgentsEnvelope, ...]:
        emitted = []
        for transport_event in self.transport.close(stream=stream):
            if stream == "stderr":
                continue
            envelope = self._parse(transport_event.payload, transport_event.raw_reference)
            if envelope is not None:
                emitted.append(envelope)
        return tuple(emitted)

    def close_all(self) -> tuple[TradingAgentsEnvelope, ...]:
        emitted = list(self.close(stream="stdout"))
        emitted.extend(self.close(stream="stderr"))
        for diagnostic in self.transport.diagnostics:
            message = f"{diagnostic.kind}:{diagnostic.message}"
            if message not in self.diagnostics:
                self.diagnostics.append(message)
        return tuple(emitted)

    def _parse(self, value: dict[str, Any], raw_reference: str) -> TradingAgentsEnvelope | None:
        if len(self.events) >= self.max_events:
            self.diagnostics.append("EVENT_COUNT_LIMIT")
            return None
        version = value.get("v")
        event = value.get("event")
        if version != EVENT_SCHEMA_VERSION or not isinstance(event, dict):
            self.diagnostics.append("INVALID_EVENT_ENVELOPE")
            return None
        sequence = value.get("seq")
        session = value.get("session")
        timestamp = _timestamp(value.get("ts"))
        event_type = event.get("type")
        if not isinstance(sequence, int) or sequence < 0 or not isinstance(session, str) or not session:
            self.diagnostics.append("INVALID_EVENT_IDENTITY")
            return None
        if timestamp is None or not isinstance(event_type, str) or not event_type:
            self.diagnostics.append("INVALID_EVENT_TIMESTAMP_OR_TYPE")
            return None
        if self._last_sequence is not None and sequence <= self._last_sequence:
            self.diagnostics.append("EVENT_SEQUENCE_OUT_OF_ORDER")
            return None
        if self.events and session != self.events[0].session:
            self.diagnostics.append("SESSION_MISMATCH")
            return None
        self._last_sequence = sequence
        safe_event = _safe(event)
        assert isinstance(safe_event, dict)
        envelope = TradingAgentsEnvelope(
            version=version,
            sequence=sequence,
            timestamp=timestamp,
            session=session,
            turn=value.get("turn") if isinstance(value.get("turn"), str) else None,
            run=value.get("run") if isinstance(value.get("run"), str) else None,
            parent=value.get("parent") if isinstance(value.get("parent"), str) else None,
            event_type=event_type,
            event=safe_event,
            raw_reference=raw_reference,
        )
        self.events.append(envelope)
        if event_type not in self._KNOWN:
            self.unknown_events.append(safe_event)
        return envelope

    def result(self, *, exit_code: int | None) -> TradingAgentsRunResult:
        terminal: TradingAgentsEnvelope | None = None
        for event in self.events:
            if event.event_type in {"turn.completed", "turn.failed", "turn.cancelled", "agent.capped"}:
                terminal = event
        completed = terminal is not None and terminal.event_type == "turn.completed"
        if exit_code == 130 or terminal and terminal.event_type == "turn.cancelled":
            status = "CANCELLED"
        elif exit_code == 2 and any(
            token in self.stderr.lower() for token in ("no model is set", "authentication", "api key", "sign in")
        ):
            status = "AUTHORIZATION_REQUIRED"
        elif exit_code == 3 or terminal and terminal.event_type == "agent.capped":
            status = "PARTIAL"
        elif exit_code not in (None, 0) or terminal and terminal.event_type == "turn.failed":
            status = "FAILED"
        elif completed and exit_code == 0:
            status = "COMPLETED"
        elif exit_code == 0 and terminal is None:
            status = "UNKNOWN"
        else:
            status = "UNKNOWN"
        answer = terminal.event.get("answer") if terminal and status == "COMPLETED" else None
        answer = answer if isinstance(answer, str) else None
        sources_value = terminal.event.get("sources", []) if terminal and completed else []
        sources = tuple(item for item in sources_value if isinstance(item, dict)) if isinstance(sources_value, list) else ()
        missing_value = terminal.event.get("missingCitations", []) if terminal and completed else []
        missing = tuple(item for item in missing_value if isinstance(item, str)) if isinstance(missing_value, list) else ()
        evidence: list[str] = []
        for item in self.events:
            candidate = item.event.get("evidence")
            if isinstance(candidate, str):
                evidence.append(candidate)
        usage_value = terminal.event.get("usage", {}) if terminal and completed else {}
        usage = {
            key: int(value)
            for key, value in usage_value.items()
            if key in {"inputTokens", "outputTokens", "reasoningTokens", "cacheReadTokens", "cacheWriteTokens"}
            and isinstance(value, int)
            and value >= 0
        } if isinstance(usage_value, dict) else {}
        diagnostics = list(self.diagnostics)
        if self.transport.diagnostics:
            diagnostics.extend(f"{item.kind}:{item.message}" for item in self.transport.diagnostics)
        if missing:
            diagnostics.append("MISSING_CITATIONS")
        if not sources and completed:
            diagnostics.append("NO_SOURCES_RECORDED")
        raw = "\n".join(self.transport.raw_records.values()).encode("utf-8")
        safe_stderr = _safe(self.stderr)
        return TradingAgentsRunResult(
            status=status,
            exit_code=exit_code,
            terminal_event=terminal.event_type if terminal else None,
            session=terminal.session if terminal else (self.events[0].session if self.events else None),
            turn=terminal.turn if terminal else None,
            answer=answer,
            sources=sources,
            missing_citations=missing,
            evidence_ids=tuple(dict.fromkeys(evidence)),
            usage=usage,
            events=tuple(self.events),
            unknown_events=tuple(self.unknown_events),
            diagnostics=tuple(dict.fromkeys(diagnostics)),
            stderr=safe_stderr if isinstance(safe_stderr, str) else "",
            raw_output_sha256=hashlib.sha256(raw).hexdigest(),
        )
