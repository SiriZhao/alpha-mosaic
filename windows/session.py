"""Run inside the locked wheel's own interpreter, never inside the source checkout."""

from __future__ import annotations

import json
import os
import runpy
import sys
import threading
import time
from importlib.metadata import version
from pathlib import Path
from typing import Any


def inspect_service(expected: str) -> dict[str, Any]:
    import plotly.graph_objects  # noqa: F401
    import streamlit  # noqa: F401

    import alphamosaic
    from alphamosaic.core.service import ApplicationService

    package = Path(alphamosaic.__file__).resolve().parent
    if (sys.version_info[:2] != (3, 12)
            or not package.is_relative_to(Path(sys.prefix).resolve())
            or not (package / "ui" / "app.py").is_file()
            or version("alphamosaic") != expected or alphamosaic.__version__ != expected):
        raise ValueError("Interpreter or package mismatch")
    service = ApplicationService()
    status = service.status()
    datasets = service.research_datasets()
    experiments = service.research_experiments()
    strategies = service.research_strategies()
    reports = service.research_recall()
    if (service.home != Path(os.environ["ALPHAMOSAIC_HOME"]).resolve()
            or status["version"] != expected or status["broker_enabled"] is not False
            or status["mode"] != "RESEARCH_ONLY" or not strategies or reports["status"] != "READY"):
        raise ValueError("Service readiness check failed")
    return {
        "version": expected, "code": str(package), "python": sys.executable,
        "home": str(service.home), "mode": status["mode"],
        "market_settings": status["market_settings"], "market_session": status["completed_session"],
        "dependencies": {**status["dependencies"], "streamlit": version("streamlit"),
                         "plotly": version("plotly")},
        "providers": status["providers"], "datasets": len(datasets),
        "experiments": len(experiments), "strategies": len(strategies),
        "latest_study": next(iter(reports["studies"]), None),
        "unverified_reports": reports["unverified_run_ids"],
    }


def watch_owner() -> None:
    # The only writer to this pipe is the supervisor. A killed supervisor must not
    # leave an invisible service running or touch a different process on the port.
    # On Windows, a blocking CRT pipe read can stall native DLL initialization
    # (including NumPy) during import. Python 3.12 supports nonblocking pipes.
    fd = sys.stdin.fileno()
    os.set_blocking(fd, False)
    while True:
        try:
            if not os.read(fd, 1):
                os._exit(1)
        except BlockingIOError:
            pass
        time.sleep(0.5)


def main(version_tag: str, port: str | None = None) -> None:
    if port:
        threading.Thread(target=watch_owner, daemon=True).start()
    snapshot = inspect_service(version_tag)
    print("AM_READY " + json.dumps(snapshot, ensure_ascii=True, allow_nan=False), flush=True)
    if not port:
        return
    sys.argv = [
        "streamlit", "run", str(Path(snapshot["code"]) / "ui" / "app.py"),
        "--server.address=127.0.0.1", f"--server.port={int(port)}", "--server.headless=true",
        "--server.fileWatcherType=none", "--browser.gatherUsageStats=false",
        "--theme.base=dark", "--theme.primaryColor=#60d7bf",
        "--theme.backgroundColor=#0b111b", "--theme.secondaryBackgroundColor=#142135",
    ]
    runpy.run_module("streamlit", run_name="__main__")


if __name__ == "__main__":
    main(*sys.argv[1:])
