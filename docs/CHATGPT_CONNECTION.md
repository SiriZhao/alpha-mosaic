# Connect Alpha Mosaic to ChatGPT

**Status: `NOT_VERIFIED`.** The local MCP server and tool package can be tested here, but this
repository has not been connected to a ChatGPT workspace. No public endpoint, tunnel, or workspace
app was created for this release candidate.

ChatGPT's current custom MCP setup is available according to account and workspace plan and
permissions. Business and Enterprise/Edu workspaces support custom MCP apps on ChatGPT web, with
creation and publishing controlled by workspace roles. Pro supports custom connections with
read/fetch permissions under its applicable developer-mode flow. Check the current OpenAI
[connection guide](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt)
before setup because plan features and UI steps can change.

## Local protocol check

The project supplies a local stdio server for local MCP clients:

```powershell
uv sync
uv run alphamosaic mcp serve
```

`plugins/alphamosaic/mcp.json` describes this local stdio mode. ChatGPT does not connect directly
to a process running on the developer machine through stdio.

The project also supplies authenticated Streamable HTTP:

```powershell
$env:ALPHAMOSAIC_MCP_TOKEN = '<store-a-long-random-token-outside-the-repository>'
uv run python -m alphamosaic.mcp.remote
```

The server binds to localhost by default and exposes `/mcp`. Its bearer token is required; it does
not use an OAuth login flow. Do not commit the token, put it in Skill files, or expose the local
port to the public Internet.

## ChatGPT connection options

Use one of these operator-managed paths:

1. **Supported Secure MCP Tunnel:** keep Alpha Mosaic bound to localhost, run the official
   [OpenAI tunnel client](https://github.com/openai/tunnel-client), and connect with the tunnel
   identifier through ChatGPT's custom MCP flow.
2. **Operator-managed HTTPS endpoint:** place the Streamable HTTP server behind TLS, access
   controls, rate limits, and secret management. The operator is responsible for the host and
   network configuration; Alpha Mosaic does not provision cloud resources.

In ChatGPT web, use the workspace's current custom MCP app flow, enter the HTTPS endpoint or
supported tunnel, configure authentication, review the discovered tools, and test a new
conversation with a harmless read-only request such as provider or system status. Workspace
admins/owners control creation and publishing where applicable. No remote connection should be
described as working until tool discovery and an actual tool call both succeed in that ChatGPT
workspace.

**Authentication compatibility remains unverified.** Alpha Mosaic's remote endpoint expects a
bearer token. Confirm that the selected ChatGPT custom-connection flow can supply the required
authorization header before treating the setup as compatible. If it cannot, use a supported
operator-managed authentication gateway or OAuth implementation only after separately reviewing
and testing that change; do not weaken or remove server authentication.

## Tool and data boundaries

The server exposes bounded research/status operations only. It does not expose arbitrary shell or
file access, credential reads, brokerage accounts, or order placement. ChatGPT custom-app
availability, connector permissions, tool calls, and data handling are governed by the user's
account and workspace policies. Review the tools presented by ChatGPT before enabling or
publishing the connection.

## Evidence record

- Local stdio initialize, paginated listing of 37 tools, and a `get_system_status` call passed on
  2026-12-03; `broker_enabled` was false.
- Remote HTTPS ChatGPT discovery and invocation: `NOT_VERIFIED`.
- OpenAI plan/workspace eligibility: depends on the operator's account; not inspected here.
- Public cloud deployment: not provisioned.
