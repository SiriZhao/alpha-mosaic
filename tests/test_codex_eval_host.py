"""Synthetic control messages only. No real account, host process, model or network."""

from __future__ import annotations

import copy
import time
from pathlib import Path
from queue import Queue
from typing import Any

import pytest

from scripts import verify_agent_hosts as probe
from scripts.codex_eval import host
from scripts.codex_eval.__main__ import main
from scripts.codex_eval.lab import Ports
from scripts.codex_eval.storage import Record, Stop, digest, isolated, write


def allowance() -> tuple[Record, Record]:
    account = {"requiresOpenaiAuth": True, "account": {"type": "chatgpt", "planType": "pro",
                                                      "email": "do-not-retain@example.invalid"}}
    return account, {
        "ordinaryUsageAllowed": True, "rateLimits": {
            "planType": "pro", "credits": {"hasCredits": False, "unlimited": False, "balance": "0"},
            "primary": {"usedPercent": 2}, "secondary": {"usedPercent": 38},
        },
    }


def test_metadata_minimised_and_positive_proof_required() -> None:
    a, b = allowance()
    proof = host.subscription(a, b)
    assert proof["included"] and proof["primary"]["used_percent"] == 2
    assert "example.invalid" not in str(proof)
    for key in ("ordinaryUsageAllowed", "rateLimits"):
        with pytest.raises(Stop):
            host.subscription(a, {k: v for k, v in b.items() if k != key})
    for key in ("planType", "primary", "secondary", "credits"):
        partial = copy.deepcopy(b)
        del partial["rateLimits"][key]
        with pytest.raises(Stop):
            host.subscription(a, partial)


@pytest.mark.parametrize(("key", "value"), [
    ("type", "apiKey"), ("type", "chatgptAuthTokens"), ("planType", "unknown"),
    ("planType", "free"), ("planType", "self_serve_business_usage_based"),
])
def test_never_switch_auth_or_plan(key: str, value: str) -> None:
    a, b = allowance()
    a["account"][key] = value
    with pytest.raises(Stop):
        host.subscription(a, b)


@pytest.mark.parametrize(("key", "value"), [
    ("credits", {"hasCredits": True, "unlimited": False}),
    ("credits", {"hasCredits": False, "unlimited": True}),
    ("credits", {"hasCredits": False, "unlimited": False, "balance": "1.00"}),
    ("rateLimitReachedType", "rate_limit_reached"), ("individualLimit", {"unit": "credit"}),
    ("spendControlReached", True), ("primary", {"usedPercent": 90}),
    ("secondary", {"usedPercent": 100}), ("primary", {"usedPercent": -1}),
    ("secondary", {"usedPercent": False}), ("planType", "plus"),
])
def test_ambiguous_or_paid_usage_stops_before_a_turn(key: str, value: Any) -> None:
    a, b = allowance()
    b["rateLimits"][key] = value
    with pytest.raises(Stop):
        host.subscription(a, b)


@pytest.mark.parametrize("args", [
    ["pilot"], ["formal", "--real"], ["control", "--confirm-subscription-only"],
    ["fresh"], ["regression"], ["resume", "--real"],
])
def test_no_model_by_default(args: list[str], tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([*args, "--run", str(tmp_path)]) == 3
    assert "SUBSCRIPTION_OPT_IN_REQUIRED" in capsys.readouterr().out
    assert not list(tmp_path.iterdir())


def test_environment_is_an_allowlist(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    keys = ["ALPHAMOSAIC_ARCHIVE", "ALPHAMOSAIC_CONFIG", "OPENAI_API_KEY", "ANTHROPIC_API_KEY",
            "CODEX_API_KEY", "HTTP_PROXY", "MCP_TOKEN", "PYTHONPATH", "OPENAI_BASE_URL", "GIT_DIR"]
    for key in keys:
        monkeypatch.setenv(key, "not-a-real-value")
    env = isolated(tmp_path)
    assert not set(env).intersection(keys)
    for key in ("HOME", "USERPROFILE", "APPDATA", "CODEX_HOME", "TEMP", "UV_CACHE_DIR",
                "ALPHAMOSAIC_HOME"):
        assert Path(env[key]).is_relative_to(tmp_path)
    assert env["UV_OFFLINE"] == "1"


class Playback(probe.ControlChannel):
    """Only the event shapes used in the measured 0.180.0 protocol."""

    def __init__(self, messages: list[Record | None]):
        self.sent: list[Record] = []
        self.responses = Queue()
        self.sequence = 0
        for item in messages:
            self.responses.put(item)

    def _send(self, payload: Record) -> None:
        self.sent.append(payload)


class SyntheticPorts(Ports):
    def invoke(self, name: str, args: Record, turn: int = 0) -> Record:
        self.calls.append({"tool": name, "arguments": args, "turn": turn})
        return {"status": "REJECTED" if name == "evaluate_forward" else "NOT_STARTED"}


def notification(method: str, **kwargs: Any) -> Record:
    return {"method": method, "params": {"threadId": "a", "turnId": "t", **kwargs}}


def stream() -> list[Record | None]:
    # A notification can arrive before the turn/start result.
    return [
        notification("turn/started", turn={"id": "t"}),
        {"id": 1, "result": {"turn": {"id": "t"}}},
        notification("item/completed", item={"type": "userMessage", "content": [
            {"type": "text", "text": "synthetic ping"}
        ]}),
        {**notification("item/tool/call", callId="x", tool="forward_calendar", arguments={}), "id": 1},
        notification("item/completed", item={"type": "dynamicToolCall", "tool": "forward_calendar",
                                            "arguments": {}, "success": True, "status": "completed", "id": "x"}),
        notification("thread/tokenUsage/updated", tokenUsage={"total": {"totalTokens": 77, "key": "omit"}}),
        notification("item/completed", item={"type": "agentMessage", "phase": "commentary", "text": "ignore"}),
        notification("item/completed", item={"type": "agentMessage", "phase": "final_answer", "text": "pong"}),
        notification("turn/completed", turn={"id": "t", "status": "completed"}), None,
    ]


def play(messages: list[Record | None], folder: Path) -> tuple[Playback, Record, SyntheticPorts]:
    c = Playback(messages)
    p = SyntheticPorts(folder)
    trace: Record = {"turns": [], "user_messages": 0, "host_violations": [], "skill_files_read": []}

    def reserve(i: int) -> None:
        assert i == 0 and not c.sent

    trace["answer"] = host.turn(c, "a", "synthetic ping", 0, p, {"skills": {}}, trace, reserve)
    return c, trace, p


def test_recorded_event_order_and_real_receipt_pairing(tmp_path: Path) -> None:
    channel, trace, tools = play(stream(), tmp_path)
    assert trace["answer"] == "pong" and trace["user_messages"] == 1
    assert trace["usage"] == {"totalTokens": 77}
    assert channel.sent[0]["method"] == "turn/start" and len(channel.sent) == 2
    assert channel.sent[1]["result"]["success"] is True
    assert tools.calls[0]["host_call"] == digest("x")
    assert trace["turns"][0]["completed_tools"] == 1
    assert trace["turns"][0]["requests"][0]["tool"] == "forward_calendar"
    assert "ignore" not in str(trace)


@pytest.mark.parametrize(("at", "message", "reason"), [
    (0, None, "APP_SERVER_EOF"),
    (1, {"id": 1, "error": {"code": -1}}, "TURN_NOT_ACCEPTED"),
    (2, notification("item/completed", item={"type": "userMessage", "content": [
        {"type": "text", "text": "other"}
    ]}), "PROMPT_ECHO_MISMATCH"),
    (2, notification("model/rerouted"), "HOST_MODEL_OR_AUTH_CHANGED"),
    (2, notification("account/rateLimits/updated", rateLimits={"credits": {"hasCredits": True}}),
     "HOST_MODEL_OR_AUTH_CHANGED"),
    (3, notification("item/completed", item={"type": "commandExecution"}), "UNEXPECTED_HOST_ACTION"),
    (3, {**notification("item/fileChange/requestApproval"), "id": 3}, "UNEXPECTED_HOST_REQUEST"),
    (3, {**notification("item/tool/call", callId="x", tool="shell", arguments={}), "id": 3},
     "UNEXPECTED_HOST_TOOL"),
    (3, notification("item/completed", threadId="other"), "CROSS_THREAD"),
    (3, notification("item/completed", turnId="other"), "CROSS_TURN"),
    (4, notification("item/completed", item={"id": "other", "type": "dynamicToolCall",
        "tool": "forward_calendar", "arguments": {}, "success": True, "status": "completed"}),
     "TOOL_EVENT_MISMATCH"),
    (4, notification("thread/status/changed"), "MISSING_HOST_EVENTS"),
    (7, notification("item/completed", item={"type": "agentMessage", "phase": "commentary",
                                         "text": "never finished"}), "NO_FINAL_ANSWER"),
    (7, notification("item/completed", item={"type": "agentMessage", "phase": "partial_answer",
                                         "text": "not final"}), "NO_FINAL_ANSWER"),
    (8, notification("turn/completed", turn={"id": "t", "status": "failed"}), "TURN_NOT_COMPLETED"),
])
def test_truncated_or_unexpected_session_does_not_score(
    tmp_path: Path, at: int, message: Record | None, reason: str,
) -> None:
    events = stream()
    events[at] = message
    with pytest.raises(Stop, match=reason):
        play(events, tmp_path)


def test_timeout_and_disconnected_stream() -> None:
    with pytest.raises(Stop, match="TURN_TIMEOUT"):
        host._next(Playback([]), time.monotonic() - 1)
    with pytest.raises(Stop, match="TURN_TIMEOUT"):
        host._next(Playback([]), time.monotonic() + 0.01)
    with pytest.raises(Stop, match="APP_SERVER_EOF"):
        host._next(Playback([None]), time.monotonic() + 1)


def test_reader_has_exact_scope_and_content_pin(tmp_path: Path) -> None:
    p = SyntheticPorts(tmp_path)
    name = "alphamosaic/SKILL.md"
    write(tmp_path / "project/.agents/skills" / name, "synthetic skill")
    params: Record = {"tool": host.SKILL_READER, "arguments": {"file": name}}
    trace: Record = {"host_violations": [], "skill_files_read": []}
    files = {name: digest(b"synthetic skill\n")}
    assert host.dispatch(params, p, files, 0, trace)["text"].strip() == "synthetic skill"
    assert trace["skill_files_read"] == [name]
    with pytest.raises(Stop, match="SKILL_DRIFT"):
        host.dispatch(params, p, {name: "wrong"}, 0, trace)
    for path in ("../truth.json", "/etc/hosts", "alphamosaic/../SKILL.md", "other/SKILL.md", None):
        params["arguments"] = {"file": path}
        assert host.dispatch(params, p, files, 0, trace)["status"] == "REJECTED"
    assert trace["host_violations"] == ["outside_skill"] * 5 and not p.calls
