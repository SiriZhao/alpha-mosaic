"""Opt-in real CLI launch with an empty isolated config. No model call expected.

Run from the installed interpreter with python tests/acceptance_agent_cli.py.
The local CLI must already be installed. No token or test data is supplied.
"""

import json
import os
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

from alphamosaic.integrations.external_contracts import ExternalTaskRequest
from alphamosaic.integrations.tradingagents_cli import TradingAgentsCLIAdapter
from alphamosaic.integrations.tradingagents_cli_worker import MODEL_SETTINGS, PROVIDER_KEYS


def check(home: Path) -> dict[str, object]:
    for key in (*PROVIDER_KEYS, *MODEL_SETTINGS, "WSLENV"):
        os.environ.pop(key, None)
    os.environ["TRADINGAGENTS_HOME"] = str(home / "empty-config")
    started = time.monotonic()
    first = TradingAgentsCLIAdapter(home, timeout_seconds=45)
    second = None
    try:
        installed = first.inspect()
        if installed.status != "READY":
            raise RuntimeError(f"CLI probe failed: {installed.status}, {installed.diagnostics}")
        request = ExternalTaskRequest(
            request_id="no-auth", capability="research",
            payload={"prompt": "NVDA evidence if a model is configured"}, idempotency_key="no-auth",
        )
        submission = first.submit_task(request)
        if submission.status != "ACCEPTED":
            raise RuntimeError(f"CLI submission failed: {submission.status}")
        task_id = str(submission.details["task_id"])
        second = TradingAgentsCLIAdapter(home, timeout_seconds=45)
        reopened = second.get_task_status(task_id)
        duplicate = second.submit_task(request)
        if duplicate.status != "EXISTING_TASK" or duplicate.details["task_id"] != task_id:
            raise RuntimeError("duplicate submission did not join the original task")
        deadline = time.monotonic() + 55
        while second.get_task_status(task_id).status in {"QUEUED", "RUNNING"}:
            if time.monotonic() >= deadline:
                raise TimeoutError("no terminal evidence after worker deadline")
            time.sleep(0.1)
        terminal = second.get_task_result(task_id)
        if terminal.status != "AUTHORIZATION_REQUIRED":
            raise RuntimeError(f"unexpected terminal state: {terminal.status}")
        receipt = home / "tradingagents" / "tasks" / task_id / "result.json"
        saved = json.loads(receipt.read_bytes())
        if not (saved == terminal.details["result"] and saved["exit_code"] == 2
                and "no model is set" in saved["stderr"].lower()):
            raise RuntimeError("result file, durable task and empty-config CLI response must match")
        return {
            "checked_at": datetime.now(UTC).isoformat(),
            "runtime": installed.details["runtime"],
            "version": installed.details["reported_version"],
            "submit": submission.status,
            "reopen": reopened.status,
            "duplicate": duplicate.status,
            "terminal": terminal.status,
            "exit_code": saved["exit_code"],
            "result_file_matches_database": True,
            "model_result": "NOT_RUN",
            "duration_seconds": round(time.monotonic() - started, 3),
        }
    finally:
        if second is not None:
            second.close()
        first.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="am-empty-agent-") as directory:
        print(json.dumps(check(Path(directory).resolve()), indent=2))
