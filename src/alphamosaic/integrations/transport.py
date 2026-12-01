"""Generic NDJSON transport for adapter-owned worker streams."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any


@dataclass(frozen=True)
class TransportEvent:
    transport_version: str
    event_type: str
    event_sequence: int
    timestamp: datetime
    payload: dict[str, Any]
    raw_reference: str
    stream: str = "stdout"


@dataclass(frozen=True)
class TransportDiagnostic:
    kind: str
    message: str
    raw_reference: str
    stream: str
    sequence: int


class NDJSONTransport:
    """Incremental parser that retains unknown and malformed input."""

    def __init__(self, *, max_event_bytes: int = 1_048_576) -> None:
        if max_event_bytes < 1:
            raise ValueError("max_event_bytes must be positive")
        self.max_event_bytes = max_event_bytes
        self._buffers: dict[str, str] = {"stdout": "", "stderr": ""}
        self._sequence = 0
        self.events: list[TransportEvent] = []
        self.diagnostics: list[TransportDiagnostic] = []
        self.raw_records: dict[str, str] = {}

    def feed(self, chunk: str | bytes, *, stream: str = "stdout") -> tuple[TransportEvent, ...]:
        if stream not in self._buffers:
            raise ValueError("stream must be stdout or stderr")
        text = chunk.decode("utf-8", errors="replace") if isinstance(chunk, bytes) else chunk
        self._buffers[stream] += text
        emitted: list[TransportEvent] = []
        while "\n" in self._buffers[stream]:
            line, self._buffers[stream] = self._buffers[stream].split("\n", 1)
            emitted.extend(self._parse_line(line, stream))
        return tuple(emitted)

    def close(self, *, stream: str = "stdout") -> tuple[TransportEvent, ...]:
        if stream not in self._buffers:
            raise ValueError("stream must be stdout or stderr")
        remainder = self._buffers[stream]
        self._buffers[stream] = ""
        if not remainder:
            return ()
        return self._parse_line(remainder, stream, final=True)

    def close_all(self) -> tuple[TransportEvent, ...]:
        emitted = list(self.close(stream="stdout"))
        emitted.extend(self.close(stream="stderr"))
        return tuple(emitted)

    def _parse_line(
        self, line: str, stream: str, *, final: bool = False
    ) -> tuple[TransportEvent, ...]:
        self._sequence += 1
        raw_reference = f"{stream}:{self._sequence}"
        self.raw_records[raw_reference] = line
        raw_bytes = line.encode("utf-8", errors="replace")
        if len(raw_bytes) > self.max_event_bytes:
            self.diagnostics.append(
                TransportDiagnostic("EVENT_TOO_LARGE", "event exceeds configured limit", raw_reference, stream, self._sequence)
            )
            return ()
        if stream == "stderr":
            self.diagnostics.append(
                TransportDiagnostic("STDERR_OUTPUT", line, raw_reference, stream, self._sequence)
            )
            return ()
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            self.diagnostics.append(
                TransportDiagnostic(
                    "INCOMPLETE_EVENT" if final else "INVALID_JSON",
                    "unterminated final event is not valid JSON" if final else "line is not valid JSON",
                    raw_reference,
                    stream,
                    self._sequence,
                )
            )
            return ()
        if not isinstance(value, dict):
            self.diagnostics.append(
                TransportDiagnostic("INVALID_EVENT", "NDJSON event must be an object", raw_reference, stream, self._sequence)
            )
            return ()
        event_type = value.get("event_type", value.get("type", "UNKNOWN"))
        if not isinstance(event_type, str) or not event_type:
            event_type = "UNKNOWN"
        timestamp_value = value.get("timestamp")
        try:
            parsed_timestamp = (
                datetime.fromisoformat(timestamp_value.replace("Z", "+00:00"))
                if isinstance(timestamp_value, str)
                else None
            )
            if parsed_timestamp is None:
                timestamp = datetime.now(UTC)
            elif parsed_timestamp.tzinfo is None or parsed_timestamp.utcoffset() is None:
                raise ValueError("timestamp must include timezone")
            else:
                timestamp = parsed_timestamp.astimezone(UTC)
        except ValueError:
            timestamp = datetime.now(UTC)
            self.diagnostics.append(
                TransportDiagnostic("INVALID_TIMESTAMP", "event timestamp was invalid", raw_reference, stream, self._sequence)
            )
        payload = value.get("payload", value)
        if not isinstance(payload, dict):
            payload = {"value": payload}
        event = TransportEvent(
            transport_version=str(value.get("transport_version", "1")),
            event_type=event_type,
            event_sequence=self._sequence,
            timestamp=timestamp,
            payload=payload,
            raw_reference=raw_reference,
            stream=stream,
        )
        self.events.append(event)
        return (event,)
