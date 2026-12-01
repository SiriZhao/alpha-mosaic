"""Contracts shared by external research framework adapters.

The contract records capability and evidence state independently.  Installing a
package, starting a process, and validating a financial result are different
facts and must never promote one another implicitly.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Protocol


class IntegrationMaturity(StrEnum):
    ADAPTER_PRESENT = "ADAPTER_PRESENT"
    INSTALLED = "INSTALLED"
    CONFIGURED = "CONFIGURED"
    AUTHENTICATED = "AUTHENTICATED"
    CALLED = "CALLED"
    COMPUTED = "COMPUTED"
    VALIDATED = "VALIDATED"


class AdapterOperation(StrEnum):
    DISCOVER = "discover"
    INSPECT = "inspect"
    INSTALL_STATUS = "install_status"
    AUTHENTICATION_STATUS = "authentication_status"
    VALIDATE_CONFIGURATION = "validate_configuration"
    SUBMIT_TASK = "submit_task"
    GET_TASK_STATUS = "get_task_status"
    GET_TASK_RESULT = "get_task_result"
    CANCEL_TASK = "cancel_task"
    HEALTH_CHECK = "health_check"


def aware_utc(value: datetime | None = None) -> datetime:
    current = value or datetime.now(UTC)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    return current.astimezone(UTC)


@dataclass(frozen=True)
class FrameworkMetadata:
    framework_id: str
    framework_name: str
    framework_version: str | None
    framework_type: str
    adapter_version: str
    runtime: str
    supported_capabilities: tuple[str, ...]
    supported_platforms: tuple[str, ...]
    license: str
    authentication_requirements: tuple[str, ...]
    data_requirements: tuple[str, ...]
    configuration_status: str
    availability_status: str


@dataclass(frozen=True)
class AdapterObservation:
    operation: AdapterOperation
    status: str
    maturity: tuple[IntegrationMaturity, ...] = ()
    details: dict[str, Any] = field(default_factory=dict)
    diagnostics: tuple[str, ...] = ()
    observed_at: datetime = field(default_factory=aware_utc)


@dataclass(frozen=True)
class ExternalTaskRequest:
    """A task request with no executable or path supplied by the caller."""

    request_id: str
    capability: str
    payload: dict[str, Any]
    idempotency_key: str


class ExternalAgentAdapter(Protocol):
    """Uniform lifecycle surface for trusted, provider-owned adapters."""

    metadata: FrameworkMetadata

    def discover(self) -> AdapterObservation: ...

    def inspect(self) -> AdapterObservation: ...

    def install_status(self) -> AdapterObservation: ...

    def authentication_status(self) -> AdapterObservation: ...

    def validate_configuration(self) -> AdapterObservation: ...

    def submit_task(self, request: ExternalTaskRequest) -> AdapterObservation: ...

    def get_task_status(self, task_id: str) -> AdapterObservation: ...

    def get_task_result(self, task_id: str) -> AdapterObservation: ...

    def cancel_task(self, task_id: str) -> AdapterObservation: ...

    def health_check(self) -> AdapterObservation: ...


def maturity_reached(observations: Sequence[AdapterObservation]) -> tuple[IntegrationMaturity, ...]:
    """Return only states supported by explicit observations."""

    reached: set[IntegrationMaturity] = set()
    for observation in observations:
        reached.update(observation.maturity)
    ordered = tuple(
        state for state in IntegrationMaturity if state in reached
    )
    return ordered
