# Connect Alpha Mosaic to ChatGPT

**Remote workspace status remains `NOT_VERIFIED`.** Local transport checks do not establish workspace eligibility, authentication or deployment. See the [OpenAI guide](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt) for current access and workspace settings.

## Local protocol check

The project supplies a local stdio server for local MCP clients:

```powershell
uv run --locked --no-dev alphamosaic mcp serve
```

`plugins/alphamosaic/mcp.json` describes this local stdio mode. ChatGPT does not connect directly
to a process running on the developer machine through stdio.

The project also supplies authenticated Streamable HTTP:

```powershell
$env:ALPHAMOSAIC_MCP_TOKEN = python -c "import secrets; print(secrets.token_urlsafe(32))"
uv run --locked --no-dev alphamosaic mcp serve --http --port 8000
```

Keep the token private and configure the authorized client with the same bearer value. The server exposes `http://127.0.0.1:8000/mcp` and a minimal unauthenticated `/health` readiness check. The SDK validates local host and origin headers. A gateway must forward compatible headers and preserve session IDs. Its bearer token is required; it does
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

- The local suite enumerates 39 tools. The opt-in `scripts/live_acceptance.py` checks paid-service-free research, retrieval after reconnect, input rejection and HTTP 401 responses. See [current results](../CURRENT_STATE.md).
- Remote HTTPS ChatGPT discovery and invocation: `NOT_VERIFIED`.
- OpenAI plan/workspace eligibility: depends on the operator's account; not inspected here.
- Public cloud deployment: not provisioned.
