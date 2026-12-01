"""Registry for adapters implementing the external framework contract."""

from __future__ import annotations

from dataclasses import dataclass

from alphamosaic.integrations.external_contracts import (
    AdapterObservation,
    ExternalAgentAdapter,
    FrameworkMetadata,
)


@dataclass(frozen=True)
class RegisteredAdapter:
    metadata: FrameworkMetadata
    adapter: ExternalAgentAdapter


class ExternalAdapterRegistry:
    def __init__(self) -> None:
        self._adapters: dict[str, RegisteredAdapter] = {}

    def register(self, adapter: ExternalAgentAdapter) -> None:
        framework_id = adapter.metadata.framework_id
        if framework_id in self._adapters:
            raise ValueError(f"adapter already registered: {framework_id}")
        self._adapters[framework_id] = RegisteredAdapter(adapter.metadata, adapter)

    def get(self, framework_id: str) -> ExternalAgentAdapter:
        try:
            return self._adapters[framework_id].adapter
        except KeyError as exc:
            raise KeyError(f"unknown framework adapter: {framework_id}") from exc

    def list(self) -> tuple[FrameworkMetadata, ...]:
        return tuple(item.metadata for item in self._adapters.values())

    def discover_all(self) -> tuple[AdapterObservation, ...]:
        return tuple(item.adapter.discover() for item in self._adapters.values())
