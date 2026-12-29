# Security

## 0.8.0 dependency notice · 2026-12-29

The [full dependency audit](https://github.com/SiriZhao/alpha-mosaic/actions/runs/52234592622/job/161529918479) failed on Pillow 13.0.0 (CVE-2026-137940). Separate local checks of the locked dependencies found no advisory in the base set (51 packages). Both the terminal set (67) and the full set including development dependencies (152) reported this one advisory. No package was skipped and no advisory was suppressed.

The [Pillow maintainer advisory](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9) names 13.1.0 as the patch. The [advisory database](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) listed no patched version and [PyPI](https://pypi.org/project/pillow/) still offered 13.0.0 as the latest release when checked. The existing optional dependency range allows 13.1.0. Keep the audit open until an available fix is locked, rebuilt and retested.

The base wheel and IDE connector do not require Pillow. The terminal, analytics and OpenBB dependencies resolve to the affected version. AlphaMosaic has no ImageMath processing or image-upload feature. Keep the terminal on loopback and use the base CLI for work that requires a clean dependency audit.

## Report a vulnerability privately

If a flaw could expose private data, run unintended code, bypass access controls or silently alter research evidence, **keep the details out of public issues, pull requests and discussions**.

Sign in to GitHub, open [AlphaMosaic Security](https://github.com/SiriZhao/alpha-mosaic/security) and choose **Report a vulnerability**. Follow [GitHub’s private reporting instructions](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/report-privately). If the button is missing, ask the maintainers for a private contact in a public issue without describing the vulnerability.

Include the affected version or commit, operating system, host and transport, expected behavior, impact and minimal steps using disposable data. Remove secrets, private file paths, account details, proprietary market data and personal research. If a credential was exposed, revoke or rotate it with the provider.

For an ordinary calculation or usability bug, see [Contributing](CONTRIBUTING.md).

## Protect your workspace

- **Trust the launcher.** Project settings can start local processes. Review the source of the installer, all configured commands and the Skills before approving a workspace in Codex, Claude Code or OpenCode. Only run connector checks against a workspace you control.
- **Know where data goes.** The native connector runs locally. Market requests send symbols to providers, and your host can pass prompts and tool results to its model service. Review the host’s data controls before entering sensitive information. Treat retrieved pages and recalled notes as untrusted material.
- **Keep local state private.** Host settings may include absolute paths. Protect the research directory, reports, cached bars, paper records and notes. Disconnecting the connector retains research. Keep credentials and SEC contact details outside the repository and out of logs.
- **Keep services local.** Use local stdio for the six Skills. Evidence and lab profiles are stdio-only. The optional HTTP MCP endpoint requires a bearer token. Its health check is public to anyone who can reach it. Keep HTTP and the local terminal on loopback. Public hosting needs a separate security review.

## Scope of protection

AlphaMosaic is a single-user research and paper evaluation tool. It offers no live brokerage or order execution. The native agent profile limits tools to study, review and paper workflows. Use the full server and optional external integrations only when their broader permissions and potential costs are appropriate.

Report checksums help detect changes to saved evidence. A user with write access to both a report and its checksum can replace both. Protect the workspace and its runtime with operating-system permissions. Keep model opinions separate from prices and filings, and independently verify consequential findings.
