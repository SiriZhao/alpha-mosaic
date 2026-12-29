"""Offline checks of the host verifier itself. No CLI, model, market or broker calls."""

import asyncio
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest

import install
from scripts import agent_smoke
from scripts import verify_agent_hosts as native
from scripts import windows_hosts as windows


def project_files(
    root: Path, monkeypatch: pytest.MonkeyPatch, *, compact: bool = False, version: str = "1",
) -> tuple[Path, Path, dict[str, list[str]]]:
    project = root / "研究 项目"
    config = project / ".codex/config.toml"
    config.parent.mkdir(parents=True)
    home = root / "home" / "研究 数据"
    monkeypatch.setattr(install, "uv", lambda: str(root / "uv.exe"))
    content = io.BytesIO()
    with zipfile.ZipFile(content, "w") as archive:
        for name in native.SKILLS:
            archive.writestr(f"alphamosaic/native_skills/{name}/SKILL.md", b"test only")
    for directory in (".agents", ".claude"):
        for name in native.skills(compact):
            target = project / directory / "skills" / name
            target.mkdir(parents=True)
            (target / "SKILL.md").write_bytes(b"test only")
    base, _ = install.runtime(
        root / "home", home,
        ("alphamosaic-0.8.0-py3-none-any.whl", content.getvalue(), b"# fixture only"),
    )
    commands = install.endpoints(base, compact=compact)
    config.write_text(install.codex_config("# preserve me\n", commands), "utf-8")
    for host, file in (("opencode", "opencode.json"), ("claude", ".mcp.json")):
        (project / file).write_text(install.json_config("", host, commands, version), "utf-8")
    return project, home, commands


def test_smoke_default_keeps_sdk_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("UV_OFFLINE", raising=False)
    monkeypatch.setenv("UV_CACHE_DIR", "unrelated")
    params = agent_smoke.server_parameters(tmp_path, {"command": "uv", "args": ["run"]})
    assert params.env is None


async def test_smoke_offline_settings_reach_stdio_child_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    expected = {
        "UV_OFFLINE": "1", "UV_CACHE_DIR": str(tmp_path / "缓存 space"),
        "UV_PYTHON_INSTALL_DIR": str(tmp_path / "py"), "UV_PYTHON_DOWNLOADS": "never",
        "UV_LINK_MODE": "copy",
    }
    for key, value in expected.items():
        monkeypatch.setenv(key, value)
    excluded = ("UV_INDEX_URL", "UV_INDEX_PRIVATE_PASSWORD", "ALPHAMOSAIC_ARCHIVE", "OPENAI_API_KEY")
    for key in excluded:
        monkeypatch.setenv(key, "must-not-be-inherited")
    probe = (
        "import json, os, pathlib, sys\n"
        "settings = {k:os.environ[k] for k in sys.argv[1:] if k in os.environ}\n"
        "pathlib.Path('child.json').write_text(json.dumps(settings), encoding='utf-8')\n"
        "print(json.dumps({'jsonrpc':'2.0','method':'notifications/initialized'}), flush=True)\n"
        "sys.stdin.readline()"
    )
    server = {"command": sys.executable, "args": ["-I", "-S", "-c", probe, *expected, *excluded]}
    params = agent_smoke.server_parameters(tmp_path, server)
    assert params.env == expected
    async with asyncio.timeout(20), agent_smoke.stdio_client(params) as streams:
        message = await streams[0].receive()
        assert not isinstance(message, Exception)
    assert json.loads((tmp_path / "child.json").read_bytes()) == expected


def test_distinct_profile_contracts_and_old_catalog() -> None:
    assert native.TOOLS == agent_smoke.TOOLS
    assert native.SKILLS == install.NATIVE
    assert set(native.CATALOGS) == set(install.PROFILES)
    assert {key: len(names) for key, names in native.CATALOGS.items()} == {
        "alphamosaic": 10, "alphamosaic-evidence": 4, "alphamosaic-lab": 14,
    }
    assert len(set().union(*native.CATALOGS.values())) == 28
    for name, tools in native.CATALOGS.items():
        assert native.inventory(name, list(tools))["tool_count"] == len(tools)
        with pytest.raises(native.ProbeFailure, match="inventory"):
            native.inventory(name, [*tools, next(iter(tools))])
        with pytest.raises(native.ProbeFailure, match="inventory"):
            native.inventory(name, [*sorted(tools)[1:], "wrong_name"])


@pytest.mark.parametrize("compact", [True, False])
@pytest.mark.parametrize("version", ["1", "2"])
def test_install_commands_are_identical_in_all_hosts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, compact: bool, version: str,
) -> None:
    project, home, commands = project_files(tmp_path, monkeypatch, compact=compact, version=version)
    for host in native.HOSTS:
        assert native.generated_commands(host, project, home, compact) == commands
        with pytest.raises(native.ProbeFailure):
            native.generated_commands(host, project, home, not compact)
        with pytest.raises(native.ProbeFailure):
            native.generated_commands(host, project, tmp_path / "foreign", compact)


@pytest.mark.parametrize("compact", [True, False])
def test_project_receipts_and_cached_payload_match_the_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, compact: bool,
) -> None:
    project, home, commands = project_files(tmp_path, monkeypatch, compact=compact)
    receipt = {
        "status": "CONNECTED", "hosts": list(native.HOSTS), "research_home": str(home),
        "servers": list(commands), "skills": list(native.skills(compact)),
    }
    main = commands[native.MAIN]
    bundle = tmp_path / "trusted-test.pyz"
    with zipfile.ZipFile(bundle, "w") as archive:
        for item in (Path(main[9]), Path(main[11])):
            archive.write(item, item.name)
    proof = native.verify_configuration(project, home, receipt, bundle, compact=compact)
    assert proof["matching_commands"] and len(proof["wheel_sha256"]) == 64
    assert set(proof["skill_sha256"]) == {f"{name}/SKILL.md" for name in native.skills(compact)}
    with pytest.raises(native.ProbeFailure):
        native.verify_configuration(project, home, {**receipt, "skills": []}, bundle, compact=compact)
    skill = project / ".claude/skills/alphamosaic/SKILL.md"
    skill.write_bytes(b"unexpected")
    with pytest.raises(native.ProbeFailure, match="Installed skill"):
        native.verify_configuration(project, home, receipt, bundle, compact=compact)
    skill.write_bytes(b"test only")
    Path(main[9]).write_text("modified cache", "utf-8")
    with pytest.raises(native.ProbeFailure, match="cache"):
        native.verify_configuration(project, home, receipt, bundle, compact=compact)


@pytest.mark.parametrize("index", [-1, -3, 11])
def test_peer_profile_cannot_change_profile_home_or_wheel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, index: int,
) -> None:
    project, home, _ = project_files(tmp_path, monkeypatch)
    file = project / "opencode.json"
    data = json.loads(file.read_bytes())
    data["mcp"][native.LAB]["command"][index] = "unexpected"
    file.write_text(json.dumps(data), "utf-8")
    with pytest.raises(native.ProbeFailure, match="profile"):
        native.generated_commands("opencode", project, home, False)


@pytest.mark.parametrize("host", native.HOSTS)
def test_skills_must_be_discovered_in_this_project(tmp_path: Path, host: str) -> None:
    entries = []
    for name in native.SKILLS:
        root = ".claude" if host == "claude" else ".agents"
        skill = tmp_path / root / "skills" / name / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text("fixture", "utf-8")
        entries.append({"name": name, "enabled": True, "path": str(skill), "location": str(skill)})
    assert set(native.discovered_skills(tmp_path, host, entries, False)) == set(native.SKILLS)
    # An installed file without a host discovery receipt must not pass.
    with pytest.raises(native.ProbeFailure):
        native.discovered_skills(tmp_path, host, entries[:-1], False)
    if host != "claude":
        entries[-1].update(path="elsewhere", location="elsewhere")
        with pytest.raises(native.ProbeFailure):
            native.discovered_skills(tmp_path, host, entries, False)


def test_opencode_rejects_substrings_and_distinguishes_native_visibility() -> None:
    lines = [f"● \033[32m{n}\033[0m connected" for n in native.servers(False)]
    report = native.opencode_servers("\n".join(lines), False)
    assert len(report) == 3
    assert all("tools" not in entry and "calls" not in entry for entry in report.values())
    with pytest.raises(native.ProbeFailure):
        native.opencode_servers("\n".join(lines[1:]), False)
    with pytest.raises(native.ProbeFailure):
        native.opencode_servers("\n".join([*lines, lines[0]]), False)


@pytest.mark.parametrize("version", ["1", "2"])
@pytest.mark.parametrize("filename", ["opencode.json", "opencode.jsonc"])
def test_opencode_after_upgrade_preserves_host_schema_and_rejects_duplicate_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version: str, filename: str,
) -> None:
    project, home, commands = project_files(tmp_path, monkeypatch, version=version)
    file = project / filename
    settings = '{\n // added by the host\n "$schema": "https://opencode.ai/config.json",\n}\n'
    file.write_text(install.json_config(settings, "opencode", commands, version), "utf-8-sig")
    assert native.generated_commands("opencode", project, home, False) == commands
    metadata = windows.unmanaged_settings(project, False, connected=True)
    assert metadata["opencode"] == {"$schema": "https://opencode.ai/config.json"}
    file.write_text('{"mcp": {}, "mcp": {}}\n', "utf-8")
    with pytest.raises(ValueError, match="Duplicate"):
        native.generated_commands("opencode", project, home, False)


@pytest.mark.parametrize("version", ["1", "2"])
def test_disconnect_allows_preserved_opencode_metadata_but_no_remaining_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version: str,
) -> None:
    project, _, _ = project_files(tmp_path, monkeypatch, version=version)
    file = project / "opencode.json"
    schema = '"$schema": "https://opencode.ai/config.json",'
    file.write_text(file.read_text("utf-8").replace("{", "{\n  " + schema, 1), "utf-8")
    before = windows.unmanaged_settings(project, False, connected=True)
    assert before["opencode"] == {"$schema": "https://opencode.ai/config.json"}
    (project / ".mcp.json").unlink()
    with pytest.raises(native.ProbeFailure):
        windows.unmanaged_settings(project, False, connected=False)
    file.write_text("{\n  " + schema + "}\n", "utf-8")
    assert before == windows.unmanaged_settings(project, False, connected=False)
    file.write_text("{}", "utf-8")
    assert before != windows.unmanaged_settings(project, False, connected=False)


def test_no_data_diagnostics_and_read_only_probes() -> None:
    replies = {
        "verify_study": {"status": "MISSING", "run_id": native.MISSING_RUN,
                         "broker_enabled": False, "diagnostics": ["NO_REPORT"]},
        "archive_registry": {"status": "READY", "strategies": ["test"], "broker_enabled": False},
        "compare_studies": {"status": "BLOCKED", "comparable": False, "deltas": None,
                            "diagnostics": ["UNVERIFIED_RUN"]},
        "research_strategies": {"status": "READY", "strategies": ["test"], "broker_enabled": False},
        "research_plans": {"status": "READY", "plans": [], "broker_enabled": False},
    }
    invoked = set()

    def invoke(name: str, **args: Any) -> dict[str, Any]:
        invoked.add(name)
        return replies[name]

    assert native.checks(native.EVIDENCE, invoke)["verify_study"]["status"] == "MISSING"
    assert native.checks(native.LAB, invoke)["research_plans"]["count"] == 0
    assert invoked == set(replies)
    replies["compare_studies"]["deltas"] = [{"fake": True}]
    with pytest.raises(native.ProbeFailure):
        native.checks(native.EVIDENCE, invoke)
    replies["verify_study"]["status"] = "READY"
    with pytest.raises(native.ProbeFailure):
        native.checks(native.EVIDENCE, invoke)


def test_project_clients_recall_and_verify_the_same_migrated_run() -> None:
    run = "a" * 32
    primary = {"status": "READY", "studies": [{"run_id": run}], "unverified_run_ids": []}
    verified = {"status": "READY", "kind": "MARKET", "run_id": run, "study_status": "COMPLETED",
                "acceptance": "REAL_DATA", "broker_enabled": False}

    def invoke(name: str, **args: Any) -> dict[str, Any]:
        if name == "research_recall":
            return primary
        if name == "get_forward_performance":
            return {"status": "NOT_CONFIGURED", "signal_count": 0, "broker_enabled": False}
        if name == "verify_study":
            if args["run_id"] == native.MISSING_RUN:
                return {"status": "MISSING", "run_id": native.MISSING_RUN, "broker_enabled": False,
                        "diagnostics": ["NO_REPORT"]}
            assert args["run_id"] == run
            return verified
        if name == "archive_registry":
            return {"status": "READY", "strategies": ["test"], "broker_enabled": False}
        assert name == "compare_studies"
        return {"status": "BLOCKED", "comparable": False, "deltas": None,
                "diagnostics": ["UNVERIFIED_RUN"]}

    assert native.checks(native.MAIN, invoke, run)["research_recall"] == "READY"
    report = native.checks(native.EVIDENCE, invoke, run)["verify_study"]
    assert report["restored"]["run_id"] == run and report["status"] == "MISSING"
    primary["unverified_run_ids"] = [run]
    with pytest.raises(native.ProbeFailure, match="migrated study"):
        native.checks(native.MAIN, invoke, run)
    verified["run_id"] = "b" * 32
    with pytest.raises(native.ProbeFailure, match="migrated study"):
        native.checks(native.EVIDENCE, invoke, run)


def test_native_codex_checks_the_same_run_and_rejects_wrong_service() -> None:
    run_id = "a" * 32
    study = {"status": "COMPLETED", "run_id": run_id, "version": "0.7.0",
             "universe": ["AAA"], "cutoff": "2025-02-03T14:00:00Z", "acceptance": "REAL_DATA",
             "parameters": {"fee_bps": 10, "slippage_bps": 5, "strategy": "test"},
             "strategy": {"result": {"observations": 0, "metrics": {
                 "return": None, "cagr": None, "max_drawdown": None,
             }}}}
    saved = {"study.json": study, "report.json": {"report": {"source_batches": {}}}}
    response = {
        "status": "READY", "run_id": run_id, "study_status": "COMPLETED", "kind": "MARKET",
        "code": "0.7.0", "universe": ["AAA"], "alpha_status": "NO_DEMONSTRATED_ALPHA",
        "cutoff": "2025-02-03T14:00:00+00:00", "input_digest": hashlib.sha256(b"{}").hexdigest(),
        "strategy": "test", "observations": 0, "costs": {"fee_bps": 10, "slippage_bps": 5},
        "metrics": {"total_return": None, "cagr": None, "max_drawdown": None},
        "broker_enabled": False, "acceptance": "REAL_DATA",
        "evidence_refs": ["sha256.json", "replay.json", "report.json#/report/source_batches",
                          "study.json#/strategy"],
    }
    channel = Mock(spec=native.ControlChannel)
    channel.request.return_value = {"isError": False, "structuredContent": response}
    assert windows.cross_check(channel, "thread", run_id, saved) == response
    channel.request.assert_called_once_with(
        "mcpServer/tool/call", threadId="thread", server=native.EVIDENCE,
        tool="verify_study", arguments={"run_id": run_id},
    )
    with pytest.raises(native.ProbeFailure):
        native.call(channel, "thread", "verify_study", server=native.LAB, run_id=run_id)
    assert channel.request.call_count == 1
    saved["report.json"]["report"]["source_batches"]["AAA"] = {"status": "MISSING"}
    with pytest.raises(native.ProbeFailure):
        windows.cross_check(channel, "thread", run_id, saved)
    saved["report.json"]["report"]["source_batches"].clear()
    response["run_id"] = "b" * 32
    with pytest.raises(native.ProbeFailure):
        windows.cross_check(channel, "thread", run_id, saved)


@pytest.mark.parametrize("tamper", [None, "study", "marker", "pin"])
def test_migration_reuses_project_and_detects_changed_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tamper: str | None,
) -> None:
    project = tmp_path / "project"
    config = project / ".codex/config.toml"
    config.parent.mkdir(parents=True)
    config.write_text("# preserve me\n", "utf-8")
    vault = tmp_path / "home" / "ide"
    monkeypatch.setattr(install, "uv", lambda: str(tmp_path / "uv.exe"))
    monkeypatch.setattr(install.subprocess, "run", lambda *args, **kwargs: None)
    wheel_bytes = io.BytesIO()
    with zipfile.ZipFile(wheel_bytes, "w") as archive:
        archive.writestr("alphamosaic/native_skill/SKILL.md", b"alphamosaic")
        for name in native.SKILLS:
            archive.writestr(f"alphamosaic/native_skills/{name}/SKILL.md", name.encode())
    current = tmp_path / "current.pyz"
    previous = tmp_path / "previous.pyz"

    def payload(old: bool) -> tuple[str, bytes, bytes]:
        version = "0.7.0" if old else "0.8.0"
        return f"alphamosaic-{version}-py3-none-any.whl", wheel_bytes.getvalue(), version.encode()

    for file in (current, previous):
        name, wheel, lock = payload(file == previous)
        with zipfile.ZipFile(file, "w") as package:
            package.writestr(name, wheel)
            package.writestr("requirements.txt", lock)
    monkeypatch.setattr(install, "payload", lambda: payload(True))
    empty = install.connect(project, set(native.HOSTS), vault, compact=True, version="1")
    home = Path(empty["research_home"])
    home.mkdir(parents=True, exist_ok=True)
    install.connect(project, set(native.HOSTS), vault, remove=True)
    request = ["AlphaMosaic.cmd", "--offline", "connect", "--project", str(project), "--host", "all"]
    seen = []
    # A structural fixture only. It contains no prices or calculated market results.
    sample = tmp_path / ("c" * 32)
    sample.mkdir()
    for entry in windows.FILES:
        (sample / entry).write_text("test only", "utf-8")
    (sample / "study.json").write_text(json.dumps({
        "run_id": sample.name, "status": "COMPLETED", "acceptance": "REAL_DATA",
        "freeze_requested": False, "frozen_signal_ids": [],
    }), "utf-8")
    (sample / "sha256.json").write_text(json.dumps({
        name: windows.fingerprint(sample / name) for name in windows.FILES
    }), "utf-8")
    digest = windows.checked_report(sample)
    (sample / "unrelated").write_text("not on the manifest", "utf-8")
    copied = home / "reports" / sample.name

    def execute(command: list[str], cwd: Path, env: dict[str, str], timeout: int) -> str:
        assert cwd == project
        old = str(previous) in command
        compact = old or "--compact" in command
        selected = command[command.index("--host") + 1]
        seen.append((old, compact, selected))
        monkeypatch.setattr(install, "payload", lambda: payload(old))
        receipt = install.connect(
            project, set(native.HOSTS) if selected == "all" else {selected},
            vault, compact=compact, version="1",
        )
        if old:
            receipt.pop("skills")
            receipt.pop("servers")
        if not old and compact:
            if tamper == "marker":
                (home / "migration-check.txt").write_text("changed fixture", "utf-8")
            elif tamper == "study":
                (copied / "report.json").write_text("tampered", "utf-8")
        return json.dumps(receipt)

    monkeypatch.setattr(native, "run", execute)

    def migrate() -> dict[str, Any]:
        return windows.migrate_project(
            previous, current, Path("python"), project, home, {}, request,
            sample, "0" * 64 if tamper == "pin" else digest,
        )

    if tamper:
        expected = {"marker": "changed existing research", "study": "Study hash mismatch",
                    "pin": "Snapshot not pinned"}
        with pytest.raises(native.ProbeFailure, match=expected[tamper]):
            migrate()
        assert windows.checked_report(sample) == digest
        if tamper == "pin":
            assert not copied.exists()
        return
    proof = migrate()
    assert seen == [(True, True, "all"), (False, False, "all"),
                    (False, True, "codex"), (False, False, "all")]
    assert proof["upgrade"] == proof["restored"]
    assert proof["compact"]["skills"] == ["alphamosaic"]
    assert (home / "migration-check.txt").read_text("utf-8") == "Keep this research folder.\n"
    assert proof["restored_run_id"] == sample.name
    assert all(proof[mode]["study_sha256"] == digest
               for mode in ("previous", "upgrade", "compact", "restored"))
    assert not (copied / "unrelated").exists()
    assert windows.checked_report(sample) == windows.checked_report(copied) == digest


def test_stdio_handshake_and_non_protocol_output() -> None:
    proc = Mock(stdin=io.StringIO(), stdout=io.StringIO(
        '{"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2025-11-25"}}\n'
        'unexpected server log\n'
    ))
    channel = native.ControlChannel(proc, "stdio")
    assert channel.request("initialize")["protocolVersion"] == "2025-11-25"
    sent = [json.loads(row) for row in proc.stdin.getvalue().splitlines()]
    assert sent[0]["jsonrpc"] == "2.0" and sent[1]["method"] == "notifications/initialized"
    with pytest.raises(native.ProbeFailure, match="non-protocol"):
        channel.request("tools/list")


def test_untrusted_status_or_error_fields_do_not_reach_receipts() -> None:
    proc = Mock(stdin=io.StringIO(), stdout=io.StringIO(
        '{"jsonrpc":"2.0","id":1,"error":{"code":"internal metadata","message":"raw details"}}\n'
    ))
    channel = native.ControlChannel(proc, "stdio")
    with pytest.raises(native.ProbeFailure, match=r"^initialize RPC error$"):
        channel.request("initialize")
    assert windows.job_receipt({"status": "DEGRADED", "job_id": "a" * 32, "acceptance": "MISSING",
                                "details": "internal metadata", "trace": "raw details"}) == {
        "status": "DEGRADED", "job_id": "a" * 32, "acceptance": "MISSING",
    }
