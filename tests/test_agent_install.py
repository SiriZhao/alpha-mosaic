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
    skill = {"SKILL.md": b"One", "references/demo.md": b"Extra"}
    monkeypatch.setattr(connector, "payload", lambda: None)
    monkeypatch.setattr(connector, "runtime", lambda *_: (command, skill))
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: None)
    return project, store, command, skill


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
        assert set(data) == {"alphamosaic", "other"}
        assert [data["alphamosaic"]["command"], *data["alphamosaic"]["args"]] == command
    assert connector.connect(project, hosts, vault, version="1")["changed"] == []
    skill["SKILL.md"] = b"Two"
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
