# Next steps (2026-12-03)

## v0.3.0-rc1 publication

- Authenticate GitHub CLI in an external terminal with `gh auth login -h github.com`, then verify `gh auth status` without exposing the token.
- Push `release/v0.3.0` and confirm the remote head equals the reviewed local commit. Recheck PR #7 CI on that exact head.
- Create and push the annotated `v0.3.0-rc1` tag only on the verified head.
- Run `gh release create v0.3.0-rc1 --prerelease --verify-tag` with the wheel, sdist, `SHA256SUMS.txt` and `docs/releases/v0.3.0-rc1.md` assets. Keep the Release out of the latest stable channel.
- Record the remote head, tag, Release URL and CI run in the delivery report after publication.

## Remaining integration gates

- Keep TradingAgents at `ADAPTER_PRESENT`/`UNAVAILABLE` until WSL can launch the pinned official 1.0.1 CLI and the user completes any required OAuth flow. Do not retry the recorded blocked task automatically.
- Supply an authorized SEC contact User-Agent before a bounded NVDA companyfacts and filing check. Keep all contact identity and credentials out of reports and Git.
- Run `pip-audit` in an environment with reachable advisory services and retain its complete output.
- Keep reconstructed OpenBB and portfolio results separate from PIT-qualified data and model inference.
- Keep ChatGPT remote MCP `NOT_VERIFIED` until an eligible account and authorized endpoint complete a real initialization and representative call.

# Next steps (2026-12-01)

## v0.3.0-rc1 delivery gates

- Finish the final full regression, Ruff, Pyright, lock, build, clean-wheel,
  MCP smoke, Skills/plugin validation and secret scan from the final source.
- Keep TradingAgents at `ADAPTER_PRESENT`/`BLOCKED` until WSL can launch the
  pinned official 1.0.1 CLI and the user completes any required OAuth flow.
  The current adapter must not retry the recorded blocked task.
- Keep the OpenBB result labelled `HISTORICAL`/`RECONSTRUCTED` and provider
  health `PARTIAL` until adjustment, corporate-action, delisting and PIT
  qualifications are independently supplied.
- Configure SEC EDGAR only with an authorized contact User-Agent, then run a
  bounded NVDA filing/companyfacts check and retain CIK, filing and cutoff
  evidence. No contact identity or credentials belong in reports or Git.
- Install the optional portfolio extra only when a controlled environment
  needs a real PyPortfolioOpt computation. Preserve fixed asset order, dates,
  input hashes, constraints and data-quality labels.
- Build final wheel/sdist and SHA256SUMS from the final candidate commit. Do
  not create a tag, formal release, or push without a separate authorization.

# Next steps (2026-11-30)

## External Agent foundation continuation (2026-12-01)

- Local implementation is isolated on `codex/external-agent-foundation-20261201`
  from verified release candidate base `10ad82483c244c5c55ac9c6d395b3105a5a1d2ef`.
  Review and merge remain separate from this branch; PR #6 remains open.
- Adapter contract, worker supervision, NDJSON transport, evidence contracts,
  and the minimal orchestration prototype are implemented. Full regression
  passed 491 tests; Ruff/Pyright passed; wheel/sdist built; wheel-target and MCP
  smoke passed. Four third-party calendar/NumPy deprecation warnings remain.
- Next: after Sol supplies a sanitized TradingAgents v1.0.1 sample, add a
  separately version-bound mapper and contract tests without modifying Sol's
  experiment or treating model commentary as verified facts.
- Next: add adapter implementations only after capability, license, data,
  install/authentication boundaries, and real call evidence are reviewed.
- Next: persist orchestration through the existing application research stores;
  add frozen-input identity across fan-out, partial/interrupted recovery, and
  result normalization before exposing this prototype via MCP or CLI.
- Next: add OS-specific resource isolation (Windows Job Objects and Linux
  cgroups/container boundaries) before running untrusted upstream code; current
  supervisor does not enforce memory, CPU, or filesystem quotas.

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
