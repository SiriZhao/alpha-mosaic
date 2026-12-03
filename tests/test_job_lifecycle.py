"""Bounded in-memory coordination never substitutes for persisted experiment state."""

import threading

import pytest

from alphamosaic.mcp.server import JobManager


def test_job_quota_and_queued_cancellation() -> None:
    jobs = JobManager(max_jobs=2, max_workers=1)
    started, release = threading.Event(), threading.Event()
    def waiting() -> str:
        started.set()
        if not release.wait(10):
            raise TimeoutError("test release missing")
        return "completed"
    first = jobs.submit(waiting)
    assert started.wait(5)
    second = jobs.submit(lambda: "must not run")
    try:
        with pytest.raises(ValueError, match="quota"):
            jobs.submit(lambda: None)
        assert jobs.status(first)["status"] == "RUNNING"
        assert jobs.status(second)["status"] == "QUEUED"
        assert jobs.cancel(first)["status"] == "RUNNING_USE_DECLARED_WORKER_DEADLINE"
        assert jobs.cancel(second)["status"] == "CANCELLED"
        assert jobs.status(second)["status"] == "CANCELLED"
    finally:
        release.set()
        jobs._executor.shutdown(wait=True, cancel_futures=True)
    assert jobs.status(first)["result"] == "completed"
    assert jobs.cancel("missing")["status"] == "UNKNOWN_OR_EXPIRED"


@pytest.mark.parametrize(
    ("function", "expected", "has_result"),
    [
        (lambda: {"status": "READY", "value": 3}, "READY", True),
        (lambda: {"status": "DEGRADED", "value": 3}, "DEGRADED", True),
        (lambda: {"status": "FAILED", "diagnostics": ["provider error"]}, "FAILED", False),
    ],
)
def test_terminal_job_state_and_result(function, expected: str, has_result: bool) -> None:
    jobs = JobManager()
    job_id = jobs.submit(function)
    try:
        state = jobs.status(job_id)
        assert state["status"] == expected
        assert ("result" in state) is has_result
        if expected in {"READY", "DEGRADED"}:
            assert state["result"]
    finally:
        jobs._executor.shutdown(wait=True, cancel_futures=True)


def test_worker_exception_is_failed_without_result() -> None:
    jobs = JobManager()

    def fail() -> None:
        raise RuntimeError("private diagnostic must not leak")

    job_id = jobs.submit(fail)
    try:
        state = jobs.status(job_id)
        assert state["status"] == "FAILED"
        assert "result" not in state
        assert state["diagnostics"] == ["RuntimeError"]
    finally:
        jobs._executor.shutdown(wait=True, cancel_futures=True)
