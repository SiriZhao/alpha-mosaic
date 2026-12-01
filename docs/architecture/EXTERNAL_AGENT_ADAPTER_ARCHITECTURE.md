# External Agent Adapter Architecture

## Scope

This document defines the shared boundary for optional external research
frameworks. It does not claim that any additional upstream framework is
installed, authenticated, called, or validated.

## Existing architecture reused

- `ApplicationService` remains the single product orchestration boundary used by
  CLI and MCP.
- `FrameworkIntegrationMatrix` remains the inventory for known upstream
  projects.
- `IntegrationRegistry` remains the descriptive provider/integration catalog.
- Existing OpenBB and TradingAgents worker modules remain provider-specific.
- `ResearchJobStatus` and experiment stores remain the existing persisted
  research lifecycle and state mechanism.
- `ResearchVerdict`, `Evidence`, `EvaluationEvidence`, and report provenance
  retain their current domain responsibilities.

The new `ExternalAgentAdapter` protocol and `ExternalAdapterRegistry` are an
extension point for future adapter-owned execution. They do not replace those
existing systems or change the current MCP and Skills contracts.

## Adapter contract

`integrations.external_contracts.ExternalAgentAdapter` specifies:

- discovery and inspection;
- installation, authentication, and configuration observations;
- task submission, status, result, and cancellation;
- health checks.

The protocol returns immutable `AdapterObservation` values. Implementations
must report only the evidence each operation observed. A successful health
check cannot mark a framework as called or computed.

`FrameworkMetadata` identifies framework/version, adapter version, runtime,
capabilities, platforms, license, authentication and data requirements, and
configuration/availability states.

`IntegrationMaturity` defines independent evidence markers:
`ADAPTER_PRESENT`, `INSTALLED`, `CONFIGURED`, `AUTHENTICATED`, `CALLED`,
`COMPUTED`, and `VALIDATED`. There is no implicit transition or inferred
promotion. `maturity_reached` only unions explicit observations.

## Registration and discovery

`ExternalAdapterRegistry` keys adapters by stable `framework_id`, rejects
duplicates, and offers explicit discovery. It does not import or install an
upstream framework and does not create a default adapter for unverified
projects.

## Task execution

Each trusted adapter constructs its own `TrustedWorkerSpec`. The spec pins the
executable name, fixed argv, allowed root, working directory, environment
allowlist, deadline, and output bound. A task caller can provide protocol input
and an idempotency key, but cannot choose an executable, working directory, or
extra argv.

The supervisor is an in-memory, bounded execution primitive. Durable research
plans remain in the existing stores. It is not a second persistent task
database and must not be exposed as a general-purpose shell tool.

## Platform and resource limits

The first implementation enforces wall-clock deadline, output size, bounded
concurrency, and process-group termination. Python standard library does not
provide uniform cross-platform CPU, memory, or filesystem sandbox limits. Those
limits must be supplied by an operating-system container/job object before
running an untrusted upstream runtime. Current workers must therefore be
trusted and locally reviewed.

## TradingAgents handoff

TradingAgents-specific argument construction, event mapping, and result
normalization are intentionally deferred until the independent v1.0.1 call
produces a sanitized real sample and verified schema. This branch does not
perform installation, OAuth, model authorization, or paid provider calls.
