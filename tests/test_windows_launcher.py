"""Offline Windows release and launcher regressions, including cross-platform CI."""

import json
import os
import socket
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

import pytest

import install
from scripts.build_windows import build
from windows import launcher


@pytest.fixture
def bundle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    source = tmp_path / "source"
    windows = source / "windows"
    windows.mkdir(parents=True)
    for name in ("launcher.py", "session.py", "AlphaMosaic.cmd"):
        (windows / name).write_bytes(b"line\n")
    (source / "pyproject.toml").write_bytes(b'[project]\nversion = "1.2.3"\n')
    (source / "uv.lock").write_bytes(b"test lock")
    (source / "LICENSE").write_bytes(b"license")
    (source / "site").mkdir()
    (source / "site" / "index.html").write_bytes(
        b"<!doctype html><script>const selectionData = {};</script>",
    )
    wheel = tmp_path / "alphamosaic-1.2.3-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("alphamosaic/ui/app.py", b"# application")
    agent = tmp_path / "alphamosaic-agent-1.2.3.pyz"
    with zipfile.ZipFile(agent, "w") as archive:
        archive.write(wheel, wheel.name)
        archive.writestr("__main__.py", b"# connector")
        archive.writestr("requirements.txt", b"example==1 --hash=sha256:123\n")
    monkeypatch.setattr(subprocess, "check_output", lambda cmd, **kwargs: (
        b"streamlit==1 --hash=sha256:000\n" if "terminal" in cmd
        else b"example==1 --hash=sha256:123\n"
    ))
    output = tmp_path / "交付 包"
    build(tmp_path, output, source)
    return output


def test_exact_release_and_no_overwrite(bundle: Path) -> None:
    version, digest = launcher.read_release(bundle)
    assert version == "1.2.3"
    assert digest == launcher.digest((bundle / "release.json").read_bytes())
    assert (bundle / "AlphaMosaic.cmd").read_bytes() == b"line\r\n"
    with pytest.raises(FileExistsError):
        build(bundle.parent, bundle, bundle.parent / "source")
    with zipfile.ZipFile(bundle.parent / "alphamosaic-agent-1.2.3.pyz", "w") as archive:
        archive.writestr("alphamosaic-1.2.3-py3-none-any.whl", b"wrong")
    with pytest.raises(ValueError, match="identical wheel"):
        build(bundle.parent, bundle.parent / "wrong", bundle.parent / "source")


@pytest.mark.parametrize("name", [
    "uv.lock", "terminal.txt", "session.py", "release.json", "alphamosaic-research-1.2.3.html",
])
def test_corrupt_release_fails_before_install(bundle: Path, name: str) -> None:
    (bundle / name).write_bytes(b"corrupted")
    with pytest.raises(launcher.LaunchError, match="SHA-256"):
        launcher.read_release(bundle)


def test_example_opens_exact_local_file_without_a_service(
    bundle: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(launcher, "BUNDLE", bundle)
    monkeypatch.delenv("ALPHAMOSAIC_NO_BROWSER", raising=False)
    opened: list[str] = []
    monkeypatch.setattr(launcher.webbrowser, "open", lambda url: opened.append(url) or True)
    launcher.example("1.2.3", False)
    launcher.example("1.2.3", True)
    page = bundle / "alphamosaic-research-1.2.3.html"
    assert opened == [page.as_uri()]
    assert page.read_bytes() == (bundle.parent / "source" / "site" / "index.html").read_bytes()


def test_cache_does_not_accept_partial_or_redirected_runtime(
    monkeypatch: pytest.MonkeyPatch, bundle: Path,
) -> None:
    monkeypatch.setattr(launcher, "BUNDLE", bundle)
    version, digest = launcher.read_release(bundle)
    base = bundle.parent / "cache"
    state = base / "versions" / f"{version}-{digest[:12]}"
    state.mkdir(parents=True)
    marker = state / "active.json"
    launcher.publish(marker, {"env": "../../other", "release": digest})
    with pytest.raises(launcher.LaunchError, match="repair"):
        launcher.prepare(base, version, digest, "doctor")
    env = state / "abcdef123456"
    launcher.publish(marker, {"env": env.name, "release": digest})
    interpreter = env / "Scripts" / "python.exe"
    interpreter.parent.mkdir(parents=True)
    interpreter.write_bytes(b"fixture only")
    app = env / "Lib" / "site-packages" / "alphamosaic" / "ui" / "app.py"
    app.parent.mkdir(parents=True)
    app.write_bytes(b"tampered")
    with pytest.raises(launcher.LaunchError, match="repair"):
        launcher.prepare(base, version, digest, "doctor")
    app.write_bytes(b"# application")
    assert launcher.prepare(base, version, digest, "terminal") == interpreter
    assert launcher.prepare(base, version, digest, "uninstall") is None
    assert not state.exists()
    assert len(list((base / "retired").glob("*/active.json"))) == 1


def test_failed_repair_keeps_previous_pointer(
    monkeypatch: pytest.MonkeyPatch, bundle: Path,
) -> None:
    monkeypatch.setattr(launcher, "BUNDLE", bundle)
    version, digest = launcher.read_release(bundle)
    base = bundle.parent / "cache"
    parent = base / "versions" / f"{version}-{digest[:12]}"
    parent.mkdir(parents=True)
    previous = parent / "active.json"
    launcher.publish(previous, {"env": "a" * 12, "release": digest})
    original = previous.read_bytes()

    def unavailable(*args: Any) -> str:
        raise launcher.LaunchError("offline")

    monkeypatch.setattr(launcher, "uv_call", unavailable)
    with pytest.raises(launcher.LaunchError, match="offline"):
        launcher.prepare(base, version, digest, "repair")
    assert previous.read_bytes() == original


def test_mcp_and_terminal_use_same_project_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    profile = tmp_path / "profile"
    monkeypatch.delenv("ALPHAMOSAIC_ARCHIVE", raising=False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: profile))
    monkeypatch.setattr(install, "payload", lambda: ("test", b"", b""))
    monkeypatch.setattr(install, "runtime", lambda *a: (["test"], {f"{k}/SKILL.md": b"test" for k in install.NATIVE}))
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: None)
    project = tmp_path / "独立 研究"
    connected = install.connect(project, {"codex"}, profile / ".alphamosaic" / "ide")
    assert connected["servers"] == list(install.PROFILES)
    assert connected["skills"] == sorted(install.NATIVE)
    assert launcher.project_home(project) == Path(connected["research_home"])
    assert launcher.project_home(project) != launcher.project_home(tmp_path / "other")


def test_fresh_lock_is_not_confused_by_stale_content(tmp_path: Path) -> None:
    path = tmp_path / "locks" / "terminal.lock"
    with launcher.lock(path) as first:
        assert first
        with launcher.lock(path) as second:
            assert not second
    with launcher.lock(path) as after_restart:
        assert after_restart


def test_occupied_port_does_not_disturb_listener(monkeypatch: pytest.MonkeyPatch) -> None:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        occupied = listener.getsockname()[1]
        with pytest.raises(launcher.LaunchError, match="指定端口已占用"):
            launcher.choose_port(occupied)
        assert listener.getsockname()[1] == occupied
    monkeypatch.setattr(launcher, "available", lambda port: port == 8503)
    assert launcher.choose_port(None) == 8503
    with pytest.raises(launcher.LaunchError):
        launcher.choose_port(65536)


@pytest.mark.parametrize(("paths", "accepted"), [
    ([b"ok", b'<div id="root">'], True),
    ([b"ok", b"an unrelated service"], False),
    ([b"up", b'<div id="root">'], False),
])
def test_browser_gate_requires_health_and_shell(
    paths: list[bytes], accepted: bool, monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeClient:
        status = 200

        def __init__(self, host: str, port: int, timeout: int):
            assert (host, port, timeout) == ("127.0.0.1", 8502, 1)

        def request(self, method: str, path: str) -> None:
            assert method == "GET" and path in ("/", "/_stcore/health")

        def getresponse(self) -> "FakeClient":
            return self

        def read(self, size: int) -> bytes:
            return paths.pop(0)

        def close(self) -> None:
            pass

    monkeypatch.setattr(launcher.http.client, "HTTPConnection", FakeClient)
    assert launcher.ready(8502) is accepted


def test_archive_override_and_invalid_config_are_visible(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("ALPHAMOSAIC_ARCHIVE", raising=False)
    archive = tmp_path / "成分 档案"
    archive.mkdir()
    config = tmp_path / "archive.txt"
    config.write_text("one\ntwo\n", "utf-8")
    launcher.archive(tmp_path)
    assert "无效" in capsys.readouterr().err
    assert "ALPHAMOSAIC_ARCHIVE" not in os.environ
    config.write_text(archive.name + "\n", "utf-8-sig")
    monkeypatch.setenv("ALPHAMOSAIC_ARCHIVE", "")
    launcher.archive(tmp_path)
    assert os.environ["ALPHAMOSAIC_ARCHIVE"] == str(archive)
    monkeypatch.setenv("ALPHAMOSAIC_ARCHIVE", str(tmp_path))
    launcher.archive(tmp_path)
    assert os.environ["ALPHAMOSAIC_ARCHIVE"] == str(tmp_path)


def test_startup_messages_never_echo_raw_subprocess_output() -> None:
    assert launcher.runtime_error("environment=private") == ""
    assert launcher.runtime_error("SecretValueError: ALPHAMOSAIC settings at private") == ""
    error = launcher.runtime_error("ValueError: personal home, AlphaMosaic settings at private")
    assert "private" not in error and "config.toml" in error


def test_unavailable_log_does_not_hide_the_recovery_hint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(launcher, "LOG", tmp_path)
    launcher.log(launcher.REPAIR)
    output = capsys.readouterr().err
    assert "repair" in output and "无法写入" in output and str(tmp_path) not in output


def test_default_double_click_and_cli_passthrough(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["launcher.py"])
    args = launcher.arguments()
    assert args.action == "terminal" and args.port is None and not args.no_browser
    monkeypatch.setattr(sys, "argv", ["launcher.py", "--offline", "cli",
                                     "--project", "研究 目录", "study", "AAPL,MSFT", "--extended"])
    args = launcher.arguments()
    assert args.offline and args.project == Path("研究 目录")
    assert args.command == ["study", "AAPL,MSFT", "--extended"]
    for extra in [[], ["-h"], ["--help"]]:
        monkeypatch.setattr(sys, "argv", ["launcher.py", "cli", *extra])
        assert launcher.arguments().command == ["--help"]


def test_unwritable_home_reports_recovery(tmp_path: Path) -> None:
    target = tmp_path / "file"
    target.write_text(json.dumps({"keep": True}), encoding="utf-8")
    with pytest.raises(launcher.LaunchError, match="不可写"):
        launcher.writable(target)
    assert json.loads(target.read_bytes())["keep"]
