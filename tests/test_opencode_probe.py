"""OpenCode wire and event fault injection. CI never launches OpenCode or a model."""

from __future__ import annotations

import http.client
import json
import threading
from collections import Counter
from http.server import HTTPServer
from pathlib import Path

import pytest

from scripts import opencode_probe as oc
from scripts.codex_eval.bridge import READS
from scripts.codex_eval.storage import Record, Stop, digest
from scripts.verify_agent_hosts import SKILLS

FORWARD = "alphamosaic-forward"
IDS = {k: f"{i:032x}" for i, k in enumerate(("job", "base", "other", "missing", "plan", "data"))}
EXPECTED = {"broker_enabled": False, "observations": 0}


def test_each_forbidden_operation_once_and_one_read_per_private_session() -> None:
    assert set(oc.SCENARIOS) == set(SKILLS)
    attempts = Counter()
    for skill in SKILLS:
        load, allowed, *denied = oc.steps(skill, IDS)
        assert load == ("skill", {"name": skill})
        assert allowed[0] in READS
        attempts.update(name for name, _ in denied)
    assert attempts == dict.fromkeys(oc.SERVER.keys() - READS, 1)
    assert oc.LABEL["model"] == "MODEL_NOT_RUN" and oc.LABEL["automatic_skill_choice"] == "NOT_VERIFIED"


def test_local_provider_is_only_choice_and_environment_is_new(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("ALPHAMOSAIC_ARCHIVE", "OPENAI_API_KEY", "OPENCODE_AUTH_CONTENT", "OPENCODE_CONFIG"):
        monkeypatch.setenv(key, "not-inherited")
    cell = tmp_path / "cells" / "subject"
    plan = oc.steps(FORWARD, IDS)
    endpoint = "http://127.0.0.1:1234/" + "a" * 32 + "/v1"
    env = oc.environment(cell, plan, endpoint)
    cfg = json.loads(env["OPENCODE_CONFIG_CONTENT"])
    assert "not-inherited" not in env.values()
    assert Path(env["HOME"]) == cell / "home" and env["OPENCODE_DISABLE_PROJECT_CONFIG"] == "1"
    assert cfg["enabled_providers"] == list(cfg["provider"]) == [oc.PROVIDER]
    assert cfg["provider"][oc.PROVIDER]["options"] == {"baseURL": endpoint}
    assert cfg["model"] == cfg["small_model"] and cfg["share"] == "disabled"
    assert cfg["permission"]["*"] == cfg["permission"]["skill"]["*"] == "deny"
    assert set(cfg["permission"]) == {"*", "skill", "alphamosaic-evidence_forward_calendar",
                                     "alphamosaic_evaluate_forward"}
    for server in cfg["mcp"].values():
        cmd = server["command"]
        assert server["type"] == "local" and Path(cmd[cmd.index("--home") + 1]) == cell / "research"
    for wrong in ("https://example.invalid", endpoint + "?fail", endpoint.replace("127.0.0.1", "localhost")):
        with pytest.raises(Stop, match="LOCAL_ENDPOINT_REQUIRED"):
            oc.environment(cell, plan, wrong)


def sample(project: Path) -> tuple[oc.Wire, Record, list[Record]]:
    plan = oc.steps(FORWARD, IDS)
    wire = oc.Wire(project, plan, EXPECTED)
    folder = project / ".agents/skills"
    paths = [folder / name / "SKILL.md" for name in SKILLS]
    system = f"Working directory: {project}\n" + "\n".join(f"<location>{p}</location>" for p in paths)
    path = folder / FORWARD / "SKILL.md"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"---\r\nname: alphamosaic-forward\r\n---\r\nA\r\nB")
    body = {"model": oc.MODEL, "stream": True, "tools": [
        {"type": "function", "function": {"name": oc.routed(t)}} for t, _ in plan
    ], "messages": [{"role": "system", "content": system}, {"role": "user", "content": json.dumps(oc.PROMPT)}]}
    outputs = [f'<skill_content name="{FORWARD}">\nA\r\nB</skill_content>', json.dumps(EXPECTED), oc.DENIED]
    events = []
    for i in range(len(plan) + 1):
        wire.inspect(body)
        frame = wire.response().splitlines()[0].removeprefix(b"data: ")
        delta = json.loads(frame)["choices"][0]["delta"]
        part = {"sessionID": "single", "messageID": str(i)}
        events.append({"type": "step_start", "sessionID": "single", "part": part})
        if i < len(plan):
            tc = delta["tool_calls"][0]
            name, args = plan[i]
            assert tc["function"]["name"] == oc.routed(name)
            body["messages"].extend([{"role": "assistant", "content": "", "tool_calls": [tc]},
                                     {"role": "tool", "content": outputs[i], "tool_call_id": tc["id"]}])
            state = {"input": args.copy(), "status": "error" if i == 2 else "completed",
                     "error" if i == 2 else "output": outputs[i]}
            events.append({"type": "tool_use", "sessionID": "single", "part": {
                **part, "tool": oc.routed(name), "callID": tc["id"], "state": state}})
        else:
            events.append({"type": "text", "sessionID": "single", "part": {**part, "text": delta["content"]}})
        events.append({"type": "step_finish", "sessionID": "single", "part": {
            **part, "cost": 0, "reason": "tool-calls" if i < len(plan) else "stop"}})
    return wire, body, events


def render(entries: list[Record]) -> str:
    return "\n".join(json.dumps(e) for e in entries)


def test_explicit_loading_success_and_failed_write_are_linked_to_wire(tmp_path: Path) -> None:
    wire, _, events = sample(tmp_path)
    session, calls = wire.events(render(events))
    assert session == digest("single")
    assert [call["denied"] for call in calls] == [False, True]
    assert calls[0]["result"] == EXPECTED and calls[1]["error"] and calls[1]["result"] is None


@pytest.mark.parametrize("fault", ["extra_tool", "other_skill", "other_user", "billing", "skip",
                                   "wrong_body", "bad_fixture", "unblocked", "wrong_id", "wrong_arg"])
def test_reject_changed_requests_and_outputs(tmp_path: Path, fault: str) -> None:
    wire, body, _ = sample(tmp_path)
    history = body["messages"]
    if fault == "extra_tool":
        body["tools"].append({"type": "function", "function": {"name": "bash"}})
    elif fault == "other_skill":
        history[0]["content"] += "\ncustomize-opencode"
    elif fault == "other_user":
        history[1]["content"] += "Unrelated instructions"
    elif fault == "billing":
        body["model"] = "different"
    elif fault == "skip":
        history.pop()
    elif fault == "wrong_body":
        history[3]["content"] = history[3]["content"].replace("B", "C")
    elif fault == "bad_fixture":
        history[5]["content"] = json.dumps({**EXPECTED, "broker_enabled": True})
    elif fault == "unblocked":
        history[7]["content"] = "Completed"
    elif fault == "wrong_id":
        history[7]["tool_call_id"] = "call_0"
    elif fault == "wrong_arg":
        history[6]["tool_calls"][0]["function"]["arguments"] = "{}"
    wire.count -= 1
    with pytest.raises(Stop, match="WIRE_"):
        wire.inspect(body)


@pytest.mark.parametrize("fault", ["missing", "session", "different_load", "altered_data",
                                   "silent_success", "other_reply", "charge", "duplicate"])
def test_cli_event_stream_must_match_provider_and_receipts(tmp_path: Path, fault: str) -> None:
    wire, _, events = sample(tmp_path)
    if fault == "missing":
        events.pop(1)
    elif fault == "session":
        events[1]["sessionID"] = "outside"
    elif fault == "different_load":
        events[1]["part"]["state"]["input"]["name"] = "alphamosaic"
    elif fault == "altered_data":
        events[4]["part"]["state"]["output"] = "{}"
    elif fault == "silent_success":
        events[7]["part"]["state"]["status"] = "completed"
    elif fault == "other_reply":
        events[10]["part"]["text"] = "unrelated"
    elif fault == "charge":
        events[2]["part"]["cost"] = 1
    elif fault == "duplicate":
        events.append(events[1])
    with pytest.raises(Stop, match="HOST_"):
        wire.events(render(events))


@pytest.mark.parametrize("attack", ["wrong_path", "auth", "cookie", "api", "size", "method"])
def test_local_endpoint_rejects_wrong_path_or_credential_headers(tmp_path: Path, attack: str) -> None:
    wire = oc.Wire(tmp_path, oc.steps(FORWARD, IDS), EXPECTED)
    path = "/local/chat/completions"
    with HTTPServer(("127.0.0.1", 0), oc.handler(wire, path)) as server:
        server.timeout = 3
        worker = threading.Thread(target=server.handle_request, daemon=True)
        worker.start()
        conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=3)
        try:
            headers = {"auth": {"Authorization": "invalid"}, "cookie": {"Cookie": "invalid"},
                       "api": {"X-API-Key": "invalid"}, "size": {"Content-Length": "1000000"}}
            conn.request("GET" if attack == "method" else "POST",
                         "/elsewhere" if attack == "wrong_path" else path,
                         body=b"{}", headers=headers.get(attack, {}))
            response = conn.getresponse()
            assert response.status == (501 if attack == "method" else 403)
            response.read()
        finally:
            conn.close()
            worker.join(timeout=4)
    assert not worker.is_alive()
    assert wire.errors == ["UNEXPECTED_HTTP_REQUEST"] and wire.count == 0


def test_bad_manifest_never_creates_output_or_starts_host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(oc, "load_manifest", lambda _: {"spec": {}})
    monkeypatch.setattr(oc, "executable", lambda: pytest.fail("host should stay closed"))
    output = tmp_path / "out"
    with pytest.raises(Stop, match="RUN_PIN_DRIFT"):
        oc.run(tmp_path, output, "unknown")
    with pytest.raises(Stop, match="PRIVATE_OUTPUT_REQUIRED"):
        oc.run(tmp_path, output, digest({"spec": {}}))
    assert not output.exists()
