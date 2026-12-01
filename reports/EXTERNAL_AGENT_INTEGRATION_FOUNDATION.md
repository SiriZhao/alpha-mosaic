# Alpha Mosaic External Agent Integration Foundation

**Date:** 2026-12-01
**Branch:** `codex/external-agent-foundation-20261201`
**Base:** `release/v0.2.0` at `10ad82483c244c5c55ac9c6d395b3105a5a1d2ef`
**Implementation commit:** `d265f5f0c690cc0266aaa680afd9664e9922960f`
**Acceptance class:** local software and fixture evidence only

## Executive result

The isolated branch adds a usable foundation for future external research
framework adapters without changing the release candidate, the original dirty
root checkout, or Sol's readiness worktree.

Implemented and tested:

- one external adapter lifecycle protocol and metadata contract;
- one adapter registry with explicit discovery;
- one bounded worker supervisor with adapter-owned commands;
- one generic incremental NDJSON transport;
- one evidence and provenance contract with source classes and conflict
  retention;
- one minimal multi-framework orchestration prototype;
- 13 new tests plus the complete existing regression suite;
- four architecture documents and this delivery report.

No TradingAgents, OpenBB, LEAN, OAuth, model, network, or paid provider call
was made by this branch. TradingAgents-specific event mapping remains
intentionally deferred until Sol's independently obtained, sanitized v1.0.1
sample is available.

## Repository and parallel-work audit

The remote was checked before branching:

- `origin/release/v0.2.0` was
  `10ad82483c244c5c55ac9c6d395b3105a5a1d2ef`.
- PR #6 was OPEN with head `release/v0.2.0` at the same SHA.
- The release worktree was clean and was not modified.
- The original root worktree was dirty before this task and remains untouched.
- Sol's `codex/agent-client-readiness-wsl2-20261201` worktree contained
  changes in Skills, MCP server, CLI, validation/smoke scripts, and lifecycle
  tests. This branch did not edit those paths.

The baseline audit found `ApplicationService`,
`FrameworkIntegrationMatrix`, `IntegrationRegistry`, existing provider and
framework adapters, isolated OpenBB/TradingAgents workers, domain evidence
contracts, report storage, and the persisted experiment lifecycle. These
remain authoritative.

## New modules

### Adapter contract and registry

- `src/alphamosaic/integrations/external_contracts.py`
  - `ExternalAgentAdapter` lifecycle protocol;
  - `FrameworkMetadata`;
  - `ExternalTaskRequest`;
  - immutable `AdapterObservation`;
  - explicit `IntegrationMaturity`;
  - maturity extraction from observed evidence.
- `src/alphamosaic/integrations/external_registry.py`
  - duplicate-safe registration by stable `framework_id`;
  - explicit lookup and discovery.

The lifecycle includes discovery, inspection, installation status,
authentication status, configuration validation, task submission/status/result,
cancellation, and health checking. Adapter presence, installation,
configuration, authentication, calls, computation, and validation are
independent observations. No method promotes another maturity state.

### Worker supervisor

- `src/alphamosaic/integrations/worker.py`

`TrustedWorkerSpec` is constructed by a trusted adapter and fixes the
executable name, fixed argv, allowed root, working directory, environment
allowlist, wall deadline, and output bound. The public submission API accepts
only stdin and an idempotency key. It does not accept a caller executable,
working directory, arbitrary environment, or extra argv.

`WorkerSupervisor` provides:

- `QUEUED`, `RUNNING`, `READY`, `FAILED`, and `CANCELLED`;
- bounded executor concurrency and active task quota;
- idempotent task IDs;
- separated stdin/stdout/stderr;
- nonzero exit, spawn failure, timeout, and cancellation handling;
- process-group/tree cancellation;
- output size bounds;
- allowlisted secret and common API/OAuth/Bearer pattern redaction;
- terminal-record retention pruning.

`READY` means process success only. An adapter must separately validate the
result before mapping it to a completed research result.

The standard library implementation does not provide cross-platform CPU,
memory, filesystem, or network sandboxing. Those limits remain an explicit
future OS/container boundary before running untrusted upstream code.

### NDJSON transport

- `src/alphamosaic/integrations/transport.py`

`NDJSONTransport` handles chunked stdout/stderr input, newline-delimited and
final unterminated lines, event length limits, invalid JSON, incomplete final
events, unknown event types, timestamps, event order, raw line references, and
stream separation. Unknown valid objects are retained as events. Stderr and
non-JSON output become diagnostics and are not treated as structured events.

The transport has no TradingAgents field assumptions and no upstream-specific
parser.

### Evidence and provenance

- `src/alphamosaic/reporting/external_evidence.py`

`ResearchEvidenceRecord` stores research run, framework/adapter versions,
execution/completion timestamps, model information, data providers and
as-of time, input/configuration hashes, raw output references, source
references, missing citations, validation status, claims, and explicit issue
codes.

`EvidenceReference` supports multiple sources per record and source classes:
`PRIMARY_SOURCE`, `SECONDARY_SOURCE`, `COMPUTED_RESULT`,
`MODEL_INFERENCE`, and `UNVERIFIED_CLAIM`.

`EvidenceIssue` represents unavailable or stale sources, data-time mismatch,
missing citations, non-reproducible computation, and unsupported model
inference. `merge_evidence` retains every record and emits conflicts when
frameworks disagree on a claim key. It does not average, overwrite, rank, or
invent confidence.

### Orchestration prototype

- `src/alphamosaic/integrations/orchestration.py`

`ResearchOrchestrator` accepts a fixed adapter set and a bounded request,
invokes adapters in parallel or serially, preserves each result, builds
framework-bound evidence through an explicit callback, and returns an
`EvidenceBundle` with conflicts intact. It does not create a second
`ApplicationService`, expose a new MCP tool, or replace existing durable
research stores.

## Documentation

- `docs/architecture/EXTERNAL_AGENT_ADAPTER_ARCHITECTURE.md`
- `docs/architecture/WORKER_SUPERVISOR_DESIGN.md`
- `docs/architecture/RESEARCH_EVIDENCE_CONTRACT.md`
- `docs/architecture/ORCHESTRATION_DESIGN.md`

The documents record the reused architecture, security boundary, lifecycle
mapping, evidence semantics, orchestration path, limitations, and future
implementation steps.

## Tests and quality gates

### New tests

`tests/test_external_agent_foundation.py` contains 13 tests covering:

- adapter protocol and registry duplicate behavior;
- fixture worker launch and stdin;
- stdout/stderr separation;
- nonzero exit;
- timeout;
- cancellation;
- spawn failure;
- concurrency quota;
- idempotency;
- secret redaction;
- NDJSON chunking and final line;
- invalid/incomplete/unknown/oversized events;
- evidence source association and explicit issue codes;
- multi-framework conflict retention and orchestration.

The worker is a local `FIXTURE` worker. It is not a TradingAgents test.

### Measured local results

- Python: 3.12.10.
- Full regression: **491 passed**, 0 failures, in **183.62 seconds**.
- Warnings: 4 existing `exchange_calendars`/NumPy deprecation warnings.
- Ruff: passed for the full repository.
- Pyright: 0 errors, 0 warnings, 0 informations for `src`, `tests`, and
  `scripts`.
- Isolated wheel/sdist build: passed.
- Wheel contents: all six new runtime modules present.
- Wheel-target install: passed.
- Installed-package MCP smoke: 32 tools listed; `RESEARCH_ONLY`; broker
  disabled.
- Secret-pattern scan over new source, tests, and documentation: no hits.

The full test run uses the repository's local Python 3.12 environment and a
repository-local pytest temporary path. No real external acceptance is implied.

## Resource and performance observations

The supervisor uses one `ThreadPoolExecutor` bounded by `max_workers`; it does
not create a persistent process pool or database. Each task retains bounded
stdout/stderr and terminal metadata in memory. Active work is limited by
`max_tasks`; terminal records are pruned after eight times that limit.

The fixture cancellation check completed in about 0.52 seconds on this Windows
host. The full regression completed in 183.62 seconds. These measurements are
local engineering observations, not production capacity guarantees.

## Sol handoff

Sol's worktree remains separate. This branch deliberately did not modify Sol's
MCP/Skills/CLI files or lifecycle tests. The generic transport is ready to
consume a future sanitized sample, but no event names or payload fields were
assumed.

When Sol has a real v1.0.1 sample:

1. preserve the raw sample and upstream version binding under the existing
   evidence rules;
2. add a separate TradingAgents adapter mapper and schema tests;
3. keep model commentary and financial facts in distinct evidence classes;
4. test the mapper against malformed, partial, unknown, and reordered events;
5. record the real external call separately from fixture integration evidence.

No installation, WSL2 setup, OAuth, Jetson action, or paid API call was
repeated.

## Remaining limitations

- The orchestration prototype is not wired into CLI/MCP or durable
  ApplicationService task storage.
- Natural-language task planning and capability compatibility checks are not
  implemented.
- Fan-out input snapshot identity and interrupted orchestration recovery are
  future work.
- The evidence claim key convention is a prototype; a typed claim model should
  precede production result normalization.
- Windows Job Objects, Linux cgroups/container isolation, memory/CPU quotas,
  and network policy are not implemented by the standard-library supervisor.
- No third-party framework was installed or called by this branch.
- No real market-data, point-in-time, license, model-provider, or alpha
  validation was performed.

## Git delivery

The branch remains independent:

```text
branch: codex/external-agent-foundation-20261201
base:   10ad82483c244c5c55ac9c6d395b3105a5a1d2ef
implementation commit: d265f5f0c690cc0266aaa680afd9664e9922960f
```

No PR #6 merge, tag, release, force push, branch deletion, or worktree
deletion was performed.

## Next implementation phase

1. Consume Sol's sanitized TradingAgents v1.0.1 event sample.
2. Add a version-bound TradingAgents adapter and mapper.
3. Persist orchestration runs through existing research stores.
4. Add frozen input identity, partial fan-out recovery, and durable
   idempotency.
5. Add reviewed OS-level resource isolation.
6. Add one real, licensed, independently reviewable external call only after
   credentials, cost, data, and evidence gates are explicitly authorized.
