# Contributing to AlphaMosaic

A small reproduction is a great first contribution. Show us a misleading ranking, a host that cannot find the Skill, or a report that needs a clearer explanation. For sensitive findings, follow the [security policy](SECURITY.md).

## Find the right place

| If you're changing… | Start here | What to check |
| --- | --- | --- |
| How the host investigates a question | [Skills and servers](docs/agent-suite.md) | Try a follow-up that reuses a report and one request that should leave the Skill idle. |
| Installation or host settings | [Workspace installer](install.py) | Use a disposable workspace. Check initial connection, upgrades, compact mode and removal alongside unrelated settings. |
| MCP tools or CLI behavior | [ApplicationService](src/alphamosaic/core/service.py) and [MCP server](src/alphamosaic/mcp/server.py) | Keep orchestration shared. Test actual tool results, cancellation or failure paths, and protocol-only stdout. |
| Data, factors or replay | [Research methodology](docs/reference/RESEARCH_METHODOLOGY.md) and [backtest assumptions](docs/reference/BACKTEST_ASSUMPTIONS.md) | Add a counterexample involving missing data, the research cutoff or execution costs. |

## Run locally

Use Python 3.12 and uv. From a clean checkout, start with the native agent tests. They exercise the MCP contract with explicit test data and require no paid account.

```sh
uv lock --check
uv sync --locked --dev
uv run --no-sync pytest -q tests/test_native_skill.py tests/test_agent_profile.py tests/test_agent_install.py tests/test_agent_suite.py
```

For the broader checks, follow the [CI workflow](.github/workflows/ci.yml). These commands cover the development environment, tool contracts and build.

```sh
uv sync --locked --all-extras --dev
uv run --no-sync ruff check .
uv run --no-sync pyright
uv run --no-sync pytest -q -W error::RuntimeWarning
uv run --no-sync python scripts/validate_skills.py
uv run --no-sync python scripts/validate_plugin.py
uv run --no-sync alphamosaic doctor
uv run --no-sync python scripts/mcp_smoke.py
uv run --no-sync python scripts/build_release.py --output dist/candidate
uv run --no-sync python scripts/build_release.py --verify dist/candidate
```

For packaging changes, follow CI's clean wheel and connector checks in fresh directories. The [agent smoke test](scripts/agent_smoke.py) starts the server configured in a trusted test workspace. It does not run the host model. Keep network checks opt-in and separate from fixture results. Report which host, platform and data source you actually exercised.

Check the six native Skills with all three servers and validate the seven portable Skills separately. A passing schema check, native client discovery and autonomous model routing are distinct observations. Keep prompt trials and private runtime evidence outside the repository.

## Make research changes reproducible

- Keep missing financial values null. Preserve the source, timezone-aware timestamps, price basis and data quality. Test that observations known after the cutoff cannot affect results. A provider failure must stay visible.
- For a strategy, state the hypothesis, universe, parameters, rebalance rule, costs, benchmark and failure conditions. Record attempted variants and any reuse of the holdout. A historical replay alone cannot establish future returns.
- Keep host notes labeled `MODEL_INFERENCE` and separate from market observations. Stay within research and paper evaluation. Do not add account access, trading routes, generic shell execution or arbitrary file reads.

## Send a pull request

Work on a focused branch and preserve existing changes. Include a regression test for a bug or a before-and-after example for a workflow change. For new dependencies, explain the need, check the license and update `uv.lock` with the manifest. Data redistribution rights need a separate review.

Review the [engineering rules](AGENTS.md). Stage only the files you intend to publish. Inspect the staged diff for personal paths, host configuration, credentials and provider data, then run the checks below. A clean scan still needs human review.

```sh
git diff --cached --check
git diff --cached
uv run --no-sync python scripts/secret_scan.py --staged
```
