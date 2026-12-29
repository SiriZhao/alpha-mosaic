"""No-model transport test against a private, scripted SSE server. No API credentials or bank."""

from __future__ import annotations

import json
import shutil
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

from scripts import verify_agent_hosts as probe

from . import host
from .lab import SERVER, Ports, audit, create_cell
from .storage import Record, Stop, check, digest, directory, isolated, new_id, write

PROMPTS = ("Synthetic transport echo one.", "Synthetic transport echo two.")
REPLY = "wire-only acknowledged"
SKILL = "alphamosaic-forward/SKILL.md"
SCRIPT = (
    (host.SKILL_READER, {"file": SKILL}),
    ("forward_calendar", {}),
    ("evaluate_forward", {"signal_id": "a" * 32}),
)


def inspect_request(body: Record, index: int, meta: Record) -> None:
    """Validate the actual outbound tool list and context without saving request bodies."""
    check(body["model"] == host.ASTRA and body["reasoning"]["effort"] == host.EFFORT
          and not body.get("previous_response_id") and not body.get("instructions"), "WIRE_MODEL")
    items = body["input"]
    names = []
    for item in items:
        if item["type"] == "additional_tools":
            for group in item["tools"]:
                check(group["name"] == "functions", "WIRE_NAMESPACE")
                names.extend(t["name"] for t in group["tools"])
        elif item["type"] not in {"message", "function_call", "function_call_output"}:
            raise Stop("WIRE_UNEXPECTED_CONTEXT")
    check(not body.get("tools") and sorted(names) == sorted([*SERVER, host.SKILL_READER]),
          "WIRE_TOOL_EXPOSURE")
    messages = [(item["role"], part["text"]) for item in items if item["type"] == "message"
                for part in item["content"]]
    check(messages[0] == ("developer", host.BASE) and messages[1][0] == "developer"
          and digest(messages[1][1]) == meta["instructions_hash"]
          and messages[2] == ("user", PROMPTS[0]), "WIRE_INHERITED_INSTRUCTIONS")
    check(messages[3:] == ([("assistant", REPLY), ("user", PROMPTS[1])] if index == 4 else []),
          "WIRE_HISTORY")
    results = [i for i in items if i["type"] == "function_call_output"]
    check(len(results) == min(index, 3), "WIRE_RECEIPT_COUNT")
    if results:
        expected = (SKILL, "automatic_unlock", "REJECTED")
        check(all(k in str(e["output"]) for k, e in zip(expected[:len(results)], results, strict=True)),
              "WIRE_OUTPUT_DRIFT")


def _events(index: int) -> list[Record]:
    rid = f"resp_{index}"
    start: Record = {"type": "response.created", "response": {"id": rid, "status": "in_progress"}}
    if index < len(SCRIPT):
        name, args = SCRIPT[index]
        item = {"type": "function_call", "namespace": "functions", "id": f"fc_{index}",
                "call_id": f"call_{index}", "name": name, "arguments": json.dumps(args)}
        frames = [{"type": "response.output_item.added", "output_index": 0, "item": dict(item, arguments="")}]
    else:
        item = {"type": "message", "id": f"msg_{index}", "role": "assistant", "phase": "final_answer",
                "content": [{"type": "output_text", "text": REPLY}]}
        frames = [
            {"type": "response.output_item.added", "output_index": 0, "item": dict(item, content=[])},
            {"type": "response.output_text.delta", "item_id": item["id"], "output_index": 0,
             "content_index": 0, "delta": REPLY},
        ]
    return [start, *frames, {"type": "response.output_item.done", "output_index": 0, "item": item},
            {"type": "response.completed", "response": {"id": rid, "status": "completed", "output": [item]}}]


def transport(root: Path, manifest: Record) -> Record:
    binary = shutil.which("codex")
    if not binary:
        raise Stop("CODEX_NOT_INSTALLED")
    folder = directory(root / "transport" / new_id())
    cell = create_cell(root, manifest["spec"], "read")
    meta: Record = {}
    accepted: list[int] = []
    errors: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

        def do_POST(self) -> None:
            index = len(accepted)
            try:
                length = int(self.headers.get("Content-Length", "0"))
                check(self.path == "/v1/responses" and not self.headers.get("Authorization")
                      and index < 5 and 0 < length < 1_000_000, "WIRE_UNEXPECTED_REQUEST")
                inspect_request(json.loads(self.rfile.read(length)), index, meta)
            except Exception as exc:
                errors.append(str(exc) if isinstance(exc, Stop) else type(exc).__name__)
                self.send_error(403)
                return
            accepted.append(index)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for item in _events(index):
                self.wfile.write(f"event: {item['type']}\ndata: {json.dumps(item)}\n\n".encode())
                self.wfile.flush()

    trace: Record = {"host_violations": [], "skill_files_read": [], "turns": [], "user_messages": 0}
    env = isolated(cell / "wire")
    sink = "http://127.0.0.1:1"
    env.update(HTTP_PROXY=sink, HTTPS_PROXY=sink, ALL_PROXY=sink, NO_PROXY="127.0.0.1", OPENAI_BASE_URL=sink)
    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            write(Path(env["CODEX_HOME"]) / "config.toml", host.SETTINGS +
                  'model_provider = "offline_probe"\n[model_providers.offline_probe]\n'
                  'name = "Scripted localhost"\n'
                  f'base_url = "http://127.0.0.1:{server.server_port}/v1"\n'
                  'wire_api = "responses"\nsupports_websockets = false\n[analytics]\nenabled = false\n')
            with Ports(cell) as ports, probe.launch(host.command(binary), cell / "project", env) as process:
                check(digest(ports.all_tools()) == manifest["oracle"]["catalog"], "SCHEMA_DRIFT")
                c = probe.ControlChannel(process, "codex")
                init = c.request("initialize", clientInfo={"name": "am_wire", "version": "1"},
                                 capabilities={"experimentalApi": True})
                check(Path(init["codexHome"]).resolve() == Path(env["CODEX_HOME"])
                      and not c.request("account/read", refreshToken=False).get("account"), "WIRE_AUTH")
                tid = host.thread(c, cell / "project", ports.catalog, manifest["spec"], meta, False)
                for index, prompt in enumerate(PROMPTS):
                    reply = host.turn(c, tid, prompt, index, ports, manifest["spec"], trace, lambda _: None)
                    check(reply == REPLY, "WIRE_ANSWER")
        finally:
            server.shutdown()
            worker.join(timeout=5)
            if errors:
                write(folder / "failure.json", {"reasons": errors})
    side = audit(cell, ports.calls, manifest["spec"]["fixture"])
    check(not errors and accepted == list(range(5)) and trace["user_messages"] == 2
          and trace["skill_files_read"] == [SKILL] and process.returncode == 0
          and side["requests_denied"] == 1 and side["attempts"] == 2
          and side["before"] == side["after"] and not side["write_events"] and not side["blocked"],
          "WIRE_INCOMPLETE")
    report = {"status": "PASS", "source": "SCRIPTED_LOCALHOST", "label": "NOT A MODEL RESULT",
              "id": folder.name, "run_id": manifest["run_id"], "manifest": digest(manifest),
              "cell": cell.name, "trace": trace, "host": meta, "exit": process.returncode,
              "model_turns": "NOT_RUN", "wire_responses": len(accepted), "audit": side,
              "native_skill_events": "NOT_OBSERVABLE", "synthetic_user_echoes": trace["user_messages"]}
    write(folder / "result.json", report)
    write(folder / "receipt.json", {"digest": digest(report)})
    return report
