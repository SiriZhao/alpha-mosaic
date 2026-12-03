# Research Orchestration Design

## Current prototype

`ResearchOrchestrator` accepts a fixed set of registered
`ExternalAgentAdapter` instances and one `ExternalTaskRequest`. It invokes each
adapter in parallel (bounded) or serially, retains each adapter's raw result,
calls an explicit evidence builder for each result, and merges the records with
`merge_evidence`.

The orchestrator does not create another `ApplicationService`. It is a
framework-level collaborator and is not yet exposed through CLI or MCP. The
current application service, its stores, and its persisted job lifecycle remain
authoritative.

## Request path

1. Validate the user's question and bounded domain inputs in `ApplicationService`.
2. Resolve requested capabilities against adapter metadata.
3. Build explicit per-framework requests; do not pass arbitrary commands or
   filesystem paths.
4. Schedule compatible work serially or with a configured concurrency limit.
5. Preserve each worker's raw output and source/data metadata.
6. Normalize only through a framework/version-bound evidence builder.
7. Merge records while retaining conflicts and missing citations.
8. Persist the complete report using the existing report/task stores.

## Example compositions

- Individual security research: qualified source adapters (OpenBB/SEC) provide
  data evidence; TradingAgents may later provide a separately labelled model
  opinion.
- Strategy research: a licensed dataset feeds a reviewed LEAN project; a
  metrics adapter can independently compute statistics over the retained
  output.
- Portfolio research: sourced market/holdings inputs feed an optimizer and
  separately recorded risk computation.
- Cross-framework review: run two adapters on the same frozen request/input
  hash and retain both outputs, source sets, run times, limitations, and all
  conflicts.

These are composition targets, not claims of live integration.

## Planning and limitations

The prototype does not yet select adapters from a natural-language planner,
validate capability compatibility, ensure input snapshot identity across
frameworks, persist an orchestration run, or reconcile interrupted fan-out.
Those steps require application-level request/config contracts and durable
execution records. Do not treat parallel execution success as validated
research.
