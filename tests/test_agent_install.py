"""Config changes in a workspace containing other MCP servers must round-trip."""

import importlib.util
import json
import subprocess
import tomllib
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("agent_connector", Path(__file__).parents[1] / "install.py")
assert spec is not None and spec.loader
connector = importlib.util.module_from_spec(spec)
spec.loader.exec_module(connector)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    project = tmp_path / "研究 repo"
    project.mkdir()
    store = tmp_path / "vault"
    command = [str(tmp_path / "程序" / "uv"), "run", "--isolated", "python", "-I", "-m", "alphamosaic.mcp.agent"]
    skill = {f"{name}/SKILL.md": b"One" for name in connector.NATIVE}
    skill["alphamosaic/references/demo.md"] = b"Extra"
    monkeypatch.setattr(connector, "detect_opencode", lambda: "1")
    monkeypatch.setattr(connector, "payload", lambda: None)
    monkeypatch.setattr(connector, "runtime", lambda *_: (command, skill))
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: None)
    return project, store, command, skill


@pytest.mark.parametrize("launcher", ["uv", "uv.EXE"])
@pytest.mark.parametrize("compact", [False, True])
def test_codex_relays_only_uv_runtime_controls_by_name(tmp_path, monkeypatch, launcher, compact):
    command = [str(tmp_path / "工具 space" / launcher), "run", "--isolated", "python", "-I"]
    commands = connector.endpoints(command, compact)
    original = '[mcp_servers.other]\ncommand = "acme"\nenv_vars = ["UNRELATED"]\n'
    keys = ["UV_OFFLINE", "UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR", "UV_PYTHON_DOWNLOADS", "UV_LINK_MODE"]
    for key in keys:
        monkeypatch.delenv(key, raising=False)
    rendered = connector.codex_config(original, commands)
    for key in (*keys, "UV_INDEX", "UV_INDEX_URL", "UV_PYTHON", "UV_EXTRA_INDEX_URL",
                "OPENAI_API_KEY", "ALPHAMOSAIC_ARCHIVE"):
        monkeypatch.setenv(key, "never-serialize-this-value")
    assert connector.codex_config(original, commands) == rendered
    assert "never-serialize-this-value" not in rendered
    servers = tomllib.loads(rendered)["mcp_servers"]
    assert servers["other"] == {"command": "acme", "env_vars": ["UNRELATED"]}
    assert len(servers) == (2 if compact else 4)
    for name, argv in commands.items():
        item = servers[name]
        assert item["env_vars"] == keys and "env" not in item
        assert [item["command"], *item["args"]] == argv


def test_evaluation_bridge_has_no_uv_environment_forwarding():
    commands = connector.endpoints(["python", "-I", "-B", "bridge.py"], compact=False)
    servers = tomllib.loads(connector.codex_config("", commands))["mcp_servers"]
    assert all(not ({"env_vars", "env"} & server.keys()) for server in servers.values())


def test_project_round_trip_preserves_comments_servers_and_sharing(setup):
    project, vault, command, skill = setup
    files = {
        ".codex/config.toml": b'\xef\xbb\xbf# keep\r\n[mcp_servers.other]\r\ncommand = "acme"\r\n',
        ".mcp.json": b'{"extra":{"x":1},"mcpServers":{"other":{"args":["}"]}}}\r\n',
        "opencode.jsonc": b'{// user\n"url":"https://foo", "mcp":{/* keep */ "other":{"type":"local","command":["x"]},},}',
    }
    for key, content in files.items():
        (project / key).parent.mkdir(exist_ok=True)
        (project / key).write_bytes(content)
    hosts = set(connector.HOSTS)
    connected = connector.connect(project, hosts, vault, version="1")
    assert connected["hosts"] == sorted(hosts)
    codex = tomllib.loads((project / ".codex/config.toml").read_text("utf-8-sig"))["mcp_servers"]
    claude = json.loads((project / ".mcp.json").read_bytes())["mcpServers"]
    opencode = (project / "opencode.jsonc").read_text("utf-8")
    assert "/* keep */" in opencode and "// user" in opencode
    assert json.loads(connector.json_plain(opencode))["mcp"]["alphamosaic"]["command"] == command
    for data in (codex, claude):
        assert set(data) == {"alphamosaic", "alphamosaic-lab", "alphamosaic-evidence", "other"}
        for profile in ("lab", "evidence"):
            assert data[f"alphamosaic-{profile}"]["args"] == command[1:] + ["--profile", profile]
        assert [data["alphamosaic"]["command"], *data["alphamosaic"]["args"]] == command
    assert connector.connect(project, hosts, vault, version="1")["changed"] == []
    skill["alphamosaic/SKILL.md"] = b"Two"
    command.append("updated")
    connector.connect(project, {"claude"}, vault, version="1")
    assert (project / ".claude/skills/alphamosaic/SKILL.md").read_bytes() == b"Two"
    connector.connect(project, {"codex"}, vault, remove=True)
    assert (project / ".agents/skills/alphamosaic/SKILL.md").read_bytes() == b"Two"
    assert (project / ".codex/config.toml").read_bytes() == files[".codex/config.toml"]
    status = connector.connect(project, set(connector.HOSTS), vault, remove=True)
    assert status["hosts"] == []
    assert not list(project.rglob("SKILL.md"))
    for key, content in files.items():
        assert (project / key).read_bytes() == content


@pytest.mark.parametrize("config", ["{}", "", '{"mcp": {}}', '{"mcp":{"servers":{"x":{"command":["test"]}}}}'])
def test_opencode_v2_and_uninstall(config, setup):
    project, vault, command, _ = setup
    path = project / "opencode.json"
    path.write_text(config, encoding="utf-8")
    connector.connect(project, {"opencode"}, vault, version="2")
    server = json.loads(path.read_bytes())["mcp"]["servers"]["alphamosaic"]
    assert server == {"type": "local", "command": command}
    connector.connect(project, {"opencode"}, vault, remove=True)
    assert path.read_text("utf-8") == config


def test_existing_or_custom_skill_is_never_replaced(setup):
    project, vault, _, _ = setup
    path = project / ".agents/skills/alphamosaic/SKILL.md"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"personal")
    with pytest.raises(ValueError, match="Preserving"):
        connector.connect(project, {"codex", "claude"}, vault)
    assert path.read_bytes() == b"personal"
    assert not (project / ".mcp.json").exists()


def test_config_collision_aborts_all_hosts(setup):
    project, vault, _, _ = setup
    path = project / "opencode.json"
    path.write_bytes(b'{"mcp":{"alphamosaic":{"type":"remote"}}}')
    with pytest.raises(ValueError, match="Unmanaged"):
        connector.connect(project, set(connector.HOSTS), vault, version="1")
    assert not (project / ".mcp.json").exists()
    assert not (project / ".codex/config.toml").exists()
    assert not list(project.rglob("SKILL.md"))


def test_incomplete_write_rolls_back_unrelated_files(setup, monkeypatch):
    project, vault, _, _ = setup
    path = project / ".mcp.json"
    path.write_bytes(b'{"another": 13}')
    original = connector.atomic

    def fail_one(path, content):
        if path.name == "config.toml":
            raise PermissionError("Simulated write failure")
        original(path, content)

    monkeypatch.setattr(connector, "atomic", fail_one)
    with pytest.raises(PermissionError):
        connector.connect(project, {"codex", "claude"}, vault)
    assert path.read_bytes() == b'{"another": 13}'
    assert not list(vault.rglob("connection.json"))


def test_upgrade_single_server_receipt_then_compact_and_remove(setup):
    project, vault, command, _ = setup
    hosts = set(connector.HOSTS)
    original = b'{\n  "mcp": {"servers": {}}\n}\n'
    path = project / "opencode.json"
    path.write_bytes(original)
    before = connector.connect(project, hosts, vault, compact=True)
    assert before["servers"] == before["skills"] == ["alphamosaic"]
    state_path, = vault.rglob("connection.json")
    legacy = json.loads(state_path.read_bytes())
    legacy.pop("servers")  # 0.7.0 receipts did not have a server list.
    state_path.write_text(json.dumps(legacy), "utf-8")
    note = Path(before["research_home"]) / "preserve.txt"
    note.parent.mkdir(parents=True)
    note.write_bytes(b"private research")
    full = connector.connect(project, {"codex"}, vault)
    assert full["research_home"] == before["research_home"]
    assert full["hosts"] == sorted(hosts)
    assert full["servers"] == list(connector.PROFILES)
    assert full["skills"] == sorted(connector.NATIVE)
    servers = json.loads(path.read_bytes())["mcp"]["servers"]
    assert servers["alphamosaic-lab"]["command"] == command + ["--profile", "lab"]
    assert len(list(project.rglob("SKILL.md"))) == 12
    assert connector.connect(project, hosts, vault)["changed"] == []
    assert connector.connect(project, {"opencode"}, vault, compact=True)["skills"] == ["alphamosaic"]
    assert len(list(project.rglob("SKILL.md"))) == 2
    connector.connect(project, hosts, vault, remove=True)
    assert path.read_bytes() == original and note.read_bytes() == b"private research"


@pytest.mark.parametrize(("name", "data"), [
    (".codex/config.toml", '[mcp_servers.alphamosaic-lab]\ncommand="mine"'),
    (".mcp.json", '{"mcpServers":{"alphamosaic-evidence":{}}}'),
    ("opencode.json", '{"mcp":{"servers":{"alphamosaic-lab":{}}}}'),
    ("opencode.jsonc", '{"mcp":{"alphamosaic-evidence":{}},}'),
    ("opencode.json", '{"mcp":{}, "mcp":{}}'),
    (".agents/skills/alphamosaic-risk/SKILL.md", "personal"),
    (".claude/skills/alphamosaic-lab/SKILL.md", "personal"),
])
def test_suite_conflict_preserves_every_host_and_user_asset(setup, name, data):
    project, vault, _, _ = setup
    path = project / name
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_bytes(data.encode())
    with pytest.raises(ValueError, match="Unmanaged|Duplicate|Preserving"):
        connector.connect(project, set(connector.HOSTS), vault)
    assert [p for p in project.rglob("*") if p.is_file()] == [path]
    assert path.read_bytes() == data.encode() and not list(vault.rglob("connection.json"))


def test_all_profiles_probed_before_changing_files(setup, monkeypatch):
    project, vault, _, _ = setup
    calls = []

    def probe(command, **kwargs):
        calls.append(command)
        if "lab" in command:
            raise subprocess.CalledProcessError(2, command)

    monkeypatch.setattr(subprocess, "run", probe)
    with pytest.raises(subprocess.CalledProcessError):
        connector.connect(project, set(connector.HOSTS), vault)
    assert len(calls) == 3 and all(c[-1] == "--probe" for c in calls)
    assert not list(project.rglob("*")) and not list(vault.rglob("connection.json"))


def test_edited_specialist_blocks_disconnect_until_resolved(setup):
    project, vault, _, _ = setup
    hosts = set(connector.HOSTS)
    connector.connect(project, hosts, vault)
    path = project / ".agents/skills/alphamosaic-archive/SKILL.md"
    path.write_bytes(b"personal")
    config = project / ".codex/config.toml"
    raw = config.read_bytes()
    with pytest.raises(ValueError, match="Preserving"):
        connector.connect(project, hosts, vault, remove=True)
    assert path.read_bytes() == b"personal" and config.read_bytes() == raw
