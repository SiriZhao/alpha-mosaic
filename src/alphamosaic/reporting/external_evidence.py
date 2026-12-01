"""Evidence and provenance contracts for external framework results."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class EvidenceSourceClass(StrEnum):
    PRIMARY_SOURCE = "PRIMARY_SOURCE"
    SECONDARY_SOURCE = "SECONDARY_SOURCE"
    COMPUTED_RESULT = "COMPUTED_RESULT"
    MODEL_INFERENCE = "MODEL_INFERENCE"
    UNVERIFIED_CLAIM = "UNVERIFIED_CLAIM"


class ValidationStatus(StrEnum):
    VERIFIED = "VERIFIED"
    PARTIAL = "PARTIAL"
    BLOCKED = "BLOCKED"
    MISSING = "MISSING"
    CONFLICTED = "CONFLICTED"


class EvidenceIssue(StrEnum):
    SOURCE_UNAVAILABLE = "SOURCE_UNAVAILABLE"
    SOURCE_STALE = "SOURCE_STALE"
    DATA_TIME_MISMATCH = "DATA_TIME_MISMATCH"
    CITATION_MISSING = "CITATION_MISSING"
    COMPUTATION_NOT_REPRODUCIBLE = "COMPUTATION_NOT_REPRODUCIBLE"
    UNSUPPORTED_MODEL_INFERENCE = "UNSUPPORTED_MODEL_INFERENCE"


@dataclass(frozen=True)
class EvidenceReference:
    reference_id: str
    source_class: EvidenceSourceClass
    locator: str | None
    title: str | None = None
    as_of: datetime | None = None
    accessible: bool = True
    stale: bool = False
    notes: tuple[str, ...] = ()
    issues: tuple[EvidenceIssue, ...] = ()


@dataclass(frozen=True)
class ResearchEvidenceRecord:
    research_run_id: str
    framework_id: str
    framework_version: str | None
    adapter_version: str
    execution_timestamp: datetime
    completion_timestamp: datetime | None
    model_provider: str | None
    model_identifier: str | None
    data_providers: tuple[str, ...]
    data_as_of: datetime | None
    input_snapshot_hash: str | None
    configuration_hash: str | None
    raw_output_reference: str | None
    source_references: tuple[EvidenceReference, ...] = ()
    missing_citations: tuple[str, ...] = ()
    validation_status: ValidationStatus = ValidationStatus.MISSING
    claims: tuple[str, ...] = ()
    issues: tuple[EvidenceIssue, ...] = ()

    def __post_init__(self) -> None:
        for value in (self.execution_timestamp, self.completion_timestamp, self.data_as_of):
            if value is not None and (value.tzinfo is None or value.utcoffset() is None):
                raise ValueError("evidence timestamps must be timezone-aware")
        if self.completion_timestamp is not None and self.completion_timestamp < self.execution_timestamp:
            raise ValueError("completion timestamp precedes execution")


@dataclass(frozen=True)
class EvidenceConflict:
    claim_key: str
    framework_ids: tuple[str, ...]
    values: tuple[str, ...]
    reason: str


@dataclass(frozen=True)
class EvidenceBundle:
    records: tuple[ResearchEvidenceRecord, ...]
    conflicts: tuple[EvidenceConflict, ...] = ()
    diagnostics: tuple[str, ...] = ()

    @property
    def validation_status(self) -> ValidationStatus:
        if self.conflicts:
            return ValidationStatus.CONFLICTED
        statuses = {record.validation_status for record in self.records}
        if ValidationStatus.VERIFIED in statuses:
            return ValidationStatus.VERIFIED
        if ValidationStatus.PARTIAL in statuses:
            return ValidationStatus.PARTIAL
        return ValidationStatus.MISSING


def merge_evidence(records: Iterable[ResearchEvidenceRecord]) -> EvidenceBundle:
    retained = tuple(records)
    grouped: dict[str, list[tuple[str, str]]] = {}
    for record in retained:
        for claim in record.claims:
            if "=" not in claim:
                continue
            key, value = claim.split("=", 1)
            grouped.setdefault(key, []).append((record.framework_id, value))
    conflicts: list[EvidenceConflict] = []
    for key, values in grouped.items():
        distinct = {value for _, value in values}
        if len(distinct) > 1:
            conflicts.append(
                EvidenceConflict(
                    claim_key=key,
                    framework_ids=tuple(framework for framework, _ in values),
                    values=tuple(value for _, value in values),
                    reason="framework outputs disagree; retain each source for review",
                )
            )
    return EvidenceBundle(records=retained, conflicts=tuple(conflicts))
