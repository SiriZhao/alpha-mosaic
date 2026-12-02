import json

import pytest

from alphamosaic.integrations.external_contracts import ExternalTaskRequest
from alphamosaic.integrations.task_store import IdempotencyConflict, PersistentTaskStore
from alphamosaic.integrations.tradingagents_cli import TradingAgentsCLIAdapter
from alphamosaic.integrations.tradingagents_events import TradingAgentsEventParser


def envelope(seq: int, event: dict, *, session: str = "s1") -> str:
    return json.dumps(
        {
            "v": 1,
            "seq": seq,
            "ts": "2026-12-01T00:00:00Z",
            "session": session,
            "turn": "t1",
            "run": "t1.main",
            "event": event,
        }
    )


def test_tradingagents_parser_preserves_sources_unknown_events_and_usage() -> None:
    parser = TradingAgentsEventParser()
    parser.feed(envelope(0, {"type": "session.started", "model": "provider/model", "version": "1.0.1"}) + "\n")
    parser.feed(envelope(1, {"type": "future.event", "source": "https://example.invalid/?token=secret"}) + "\n")
    parser.feed(
        envelope(
            2,
            {
                "type": "turn.completed",
                "answer": "NVDA review [e1]",
                "sources": [{"id": "e1", "title": "SEC", "url": "https://sec.gov/filing"}],
                "missingCitations": ["e9"],
                "usage": {"inputTokens": 4, "outputTokens": 5},
                "durationMs": 10,
            },
        )
        + "\n"
    )
    result = parser.result(exit_code=0)
    assert result.status == "COMPLETED"
    assert result.evidence_ids == ()
    assert result.sources[0]["id"] == "e1"
    assert result.missing_citations == ("e9",)
    assert result.usage["outputTokens"] == 5
    assert result.unknown_events[0]["type"] == "future.event"
    assert "secret" not in json.dumps(result.unknown_events)
    assert "MISSING_CITATIONS" in result.diagnostics


def test_tradingagents_parser_maps_exit_and_terminal_states() -> None:
    parser = TradingAgentsEventParser()
    parser.feed(envelope(0, {"type": "turn.cancelled"}) + "\n")
    assert parser.result(exit_code=130).status == "CANCELLED"
    failed = TradingAgentsEventParser()
    failed.feed(envelope(0, {"type": "turn.failed", "error": {"kind": "auth", "message": "denied"}}) + "\n")
    assert failed.result(exit_code=1).status == "FAILED"
    assert TradingAgentsEventParser().result(exit_code=0).status == "UNKNOWN"


def test_persistent_task_store_rejects_conflicting_idempotency_and_fences_active(tmp_path) -> None:
    store = PersistentTaskStore(tmp_path, framework_id="tradingagents")
    first = store.create(
        idempotency_key="same",
        request={"prompt": "NVDA"},
        framework_version="1.0.1",
        config_hash="cfg",
    )
    assert store.create(
        idempotency_key="same",
        request={"prompt": "NVDA"},
        framework_version="1.0.1",
        config_hash="cfg",
    )["task_id"] == first["task_id"]
    with pytest.raises(IdempotencyConflict):
        store.create(
            idempotency_key="same",
            request={"prompt": "AAPL"},
            framework_version="1.0.1",
            config_hash="cfg",
        )
    reopened = PersistentTaskStore(tmp_path, framework_id="tradingagents")
    assert reopened.get(first["task_id"])["status"] == "INTERRUPTED"


def test_cli_adapter_fails_closed_without_a_runtime(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("alphamosaic.integrations.tradingagents_cli.shutil.which", lambda _: None)
    adapter = TradingAgentsCLIAdapter(tmp_path)
    assert adapter.discover().status == "NOT_INSTALLED"
    result = adapter.submit_task(
        ExternalTaskRequest(
            request_id="request-1",
            capability="research",
            payload={"prompt": "NVDA"},
            idempotency_key="k",
        )
    )
    assert result.status == "NOT_INSTALLED"
    adapter.close()
