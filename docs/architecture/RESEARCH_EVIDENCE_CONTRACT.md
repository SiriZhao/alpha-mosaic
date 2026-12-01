# Research Evidence Contract

## Purpose

`reporting.external_evidence` preserves framework provenance and disagreement.
It does not calculate a return probability, rank conflicting opinions, or
assign confidence.

## Run metadata

`ResearchEvidenceRecord` records research run, framework and adapter versions,
execution/completion timestamps, model provider/identifier, data providers and
as-of time, input/configuration hashes, raw output reference, source references,
missing citations, validation status, and claim strings.

Every present timestamp must be timezone-aware; completion cannot predate
execution. `EvidenceReference` records source class, locator, title, as-of time,
accessibility, staleness, and notes. Each record may reference multiple
sources. Source classes are `PRIMARY_SOURCE`, `SECONDARY_SOURCE`,
`COMPUTED_RESULT`, `MODEL_INFERENCE`, and `UNVERIFIED_CLAIM`.

## Validation and missing evidence

Validation is one of `VERIFIED`, `PARTIAL`, `BLOCKED`, `MISSING`, or
`CONFLICTED`. Missing citations remain explicit. Per-source `accessible` and
`stale` flags preserve unavailable or old references. Adapters should add
diagnostics for time mismatch, absent citations, irreproducible computation,
and unsupported model inference; no value is silently filled.

`EvidenceIssue` provides stable issue codes for unavailable/stale sources,
data-time mismatch, missing citation, computation that cannot be reproduced,
and unsupported model inference.

`VALIDATED` maturity is separate from an evidence record's validation status:
the former is framework integration evidence, while the latter describes this
research result's evidence review.

## Multiple frameworks

`merge_evidence` retains every original record and detects differing values for
the same `key=value` claim key. It emits `EvidenceConflict` with every
framework/value pair. It never averages or overwrites a result. A production
claim schema should replace the prototype's string key convention before
external claims are normalized.

## Integrity and boundaries

Hashes identify exact input/configuration snapshots when supplied; they do not
prove source correctness or point-in-time qualification. A raw output
reference is a locator, not a guarantee of durable storage. Provider source
terms and redistribution restrictions continue to apply. No research output
may automatically promote a strategy or assert demonstrated alpha.
