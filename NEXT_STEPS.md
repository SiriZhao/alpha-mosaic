# Next steps (2026-11-30)

## v0.2.0 candidate status

- Candidate branch: `release/v0.2.0`, pushed to origin. PR #6 is open and Draft. Hosted CI run `46459167989` passed on candidate source head `0d40f13`, including 478 tests, Windows, Linux, macOS, and the full quality job. Check the PR for the latest documentation-only head and checks.
- Local verification on the candidate: 478 tests passed; Ruff, Pyright, lock check, Skills/tool validation, secret scan, wheel/sdist build, clean-wheel CLI and MCP smoke passed. Coverage is 82.54% overall and 90.7% across core quantitative modules. Fixture parity is software evidence only.
- Historical PRs #1?#5 remain open and unchanged. The old root worktree and its dirty files remain preserved; only the reviewed, evolved capabilities shared with the candidate are counted as integrated.

## Remaining gates

1. Preserve Draft status pending human review and additional integration work. Do not create the v0.2.0 tag or formal Release from this candidate yet.
2. Rebuild `dist/` from the final source and verify artifact hashes after the next source/documentation commit.
3. Keep OpenBB/Nasdaq live data `UNAVAILABLE` after the observed no-bars/HTTP 403 result. Obtain authorized, licensed point-in-time prices, corporate actions, historical constituents, and delisting coverage before qualifying historical performance.
4. Keep TradingAgents `ADAPTER_STALE` until its current official runtime is ported and invoked; keep Danelfin `NOT_CONFIGURED` without authorized credentials; LEAN and other reviewed frameworks are not validated calls.
5. Keep ChatGPT remote MCP `NOT_VERIFIED` until a real eligible ChatGPT workspace successfully initializes, lists tools, and calls a representative tool over an authorized endpoint.
6. Expand genuine multi-framework and full research-workflow validation. Existing QuantStats comparison is FIXTURE/offline parity only and does not establish live cross-framework research or alpha.
