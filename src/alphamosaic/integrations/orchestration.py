"""Small multi-framework orchestration prototype.

The prototype coordinates already registered adapters and merges evidence
without averaging or hiding disagreement.  ApplicationService remains the
single product orchestration boundary; this component is a pure collaborator
that can be called by an adapter-aware service method later.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Protocol

from alphamosaic.integrations.external_contracts import ExternalAgentAdapter, ExternalTaskRequest
from alphamosaic.reporting.external_evidence import (
    EvidenceBundle,
    ResearchEvidenceRecord,
    merge_evidence,
)


class ResearchAdapter(Protocol):
    metadata: object

    def submit_task(self, request: ExternalTaskRequest) -> object: ...


@dataclass(frozen=True)
class OrchestrationResult:
    request_id: str
    adapter_results: tuple[object, ...]
    evidence: EvidenceBundle


class ResearchOrchestrator:
    def __init__(self, adapters: Iterable[ExternalAgentAdapter], *, max_parallel: int = 2) -> None:
        self._adapters = tuple(adapters)
        if max_parallel < 1:
            raise ValueError("max_parallel must be positive")
        self._max_parallel = max_parallel

    def run(
        self,
        request: ExternalTaskRequest,
        *,
        evidence_builder: Callable[[ExternalAgentAdapter, object], ResearchEvidenceRecord],
        parallel: bool = True,
    ) -> OrchestrationResult:
        def invoke(adapter: ExternalAgentAdapter) -> tuple[object, ResearchEvidenceRecord]:
            result = adapter.submit_task(request)
            return result, evidence_builder(adapter, result)

        if parallel and len(self._adapters) > 1:
            with ThreadPoolExecutor(max_workers=self._max_parallel) as pool:
                pairs = tuple(pool.map(invoke, self._adapters))
        else:
            pairs = tuple(invoke(adapter) for adapter in self._adapters)
        return OrchestrationResult(
            request_id=request.request_id,
            adapter_results=tuple(result for result, _ in pairs),
            evidence=merge_evidence(record for _, record in pairs),
        )
