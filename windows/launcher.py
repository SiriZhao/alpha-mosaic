"""Integrity-checked Windows launcher. The bootstrap needs only CPython 3.12 and uv."""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import queue
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

BUNDLE = Path(__file__).resolve().parent
REPAIR = "请运行 AlphaMosaic.cmd repair 重新准备独立环境。"
REREAD = "交付文件校验失败，请核对 SHA-256 后重新解压到新目录。"


class LaunchError(Exception):
    """Safe-to-log messages only. Do not interpolate user inputs or subprocess output."""


def log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)
    if LOG is not None:
        try:
            with LOG.open("a", encoding="utf-8") as handle:
                print(datetime.now(UTC).isoformat(), message, file=handle)
        except OSError:
            print("无法写入诊断日志。请检查磁盘空间和目录权限。", file=sys.stderr, flush=True)


LOG: Path | None = None


def digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def read_release(folder: Path) -> tuple[str, str]:
    try:
        raw = (folder / "release.json").read_bytes()
        release = json.loads(raw)
        version = release["version"]
        expected = {
            "AlphaMosaic.cmd", "launcher.py", "session.py", "uv.lock", "terminal.txt", "LICENSE",
            f"alphamosaic-{version}-py3-none-any.whl", f"alphamosaic-agent-{version}.pyz",
            f"alphamosaic-research-{version}.html",
        }
        if not re.fullmatch(r"\d+\.\d+\.\d+", version) or set(release["sha256"]) != expected:
            raise LaunchError(REREAD)
        for name in sorted(expected):
            item = folder / name
            if item.resolve().parent != folder or digest(item.read_bytes()) != release["sha256"][name]:
                raise LaunchError(f"{name} {REREAD}")
        return version, digest(raw)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise LaunchError(REREAD) from exc


def project_home(project: Path) -> Path:
    # Keep this in lockstep with install.py. The same project always opens the
    # same verified reports in Codex, the CLI and the local terminal.
    key = digest(os.fsencode(os.path.normcase(str(project.expanduser().resolve()))))[:20]
    return Path.home() / ".alphamosaic" / "ide" / "workspaces" / key / "research"


def archive(folder: Path) -> None:
    configured = os.environ.get("ALPHAMOSAIC_ARCHIVE")
    try:
        if not configured and (folder / "archive.txt").is_file():
            lines = (folder / "archive.txt").read_text("utf-8-sig").strip().splitlines()
            if len(lines) != 1 or not lines[0].strip():
                raise ValueError
            configured = str(folder / Path(lines[0].strip()).expanduser())
        if not configured:
            log("历史成分档案未配置。如需重放，请在 archive.txt 写入数据目录。")
            return
        path = Path(configured).expanduser().resolve()
        os.environ["ALPHAMOSAIC_ARCHIVE"] = str(path)
        if not path.is_dir():
            log("历史成分档案目录不可用。请检查 archive.txt 或 ALPHAMOSAIC_ARCHIVE。")
        else:
            log("已定位历史成分档案。执行研究时另行验证数据摘要。")
    except (OSError, ValueError):
        log("档案设置无效。请在 archive.txt 写入一行 UTF-8 数据目录。")


def writable(path: Path) -> None:
    try:
        path.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path) as handle:
            handle.write(b"check")
    except OSError as exc:
        raise LaunchError("目录不可写，请检查磁盘空间、数据目录和当前用户权限。") from exc


@contextmanager
def lock(path: Path, timeout: float = 0) -> Iterator[bool]:
    """An OS byte lock, automatically released on crash, never a stale PID kill."""
    path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout
    with path.open("a+b") as handle:
        while True:
            handle.seek(0)
            try:
                if sys.platform == "win32":
                    import msvcrt

                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    yield False
                    return
                time.sleep(0.25)
        yield True


def publish(path: Path, data: dict[str, Any]) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stage:
        stage.write(json.dumps(data).encode())
    Path(stage.name).replace(path)


def uv_call(args: list[str], operation: str) -> str:
    executable = os.getenv("AM_UV") or shutil.which("uv")
    if not executable:
        raise LaunchError("找不到 uv。请执行 winget install --id astral-sh.uv -e 并重新打开终端。")
    try:
        result = subprocess.run(
            [executable, "--no-config", *args], cwd=BUNDLE, capture_output=True, timeout=600,
            encoding="utf-8", errors="replace",
        )
    except subprocess.TimeoutExpired as exc:
        raise LaunchError(f"{operation}超时。请检查网络、代理和磁盘空间后重试。") from exc
    if result.returncode:
        details = result.stderr.lower()
        cause = "请检查网络和缓存权限。"
        if "offline" in details:
            cause = "离线缓存不完整。请联网执行 AlphaMosaic.cmd repair。"
        elif "hash mismatch" in details or "hashes" in details:
            cause = "依赖摘要不符。请重新检查安装包及受信任的软件源。"
        elif "space" in details:
            cause = "请检查磁盘可用空间。"
        elif "permission" in details or "os error 5" in details:
            cause = "请检查当前用户的缓存和安装目录权限。"
        elif "pip check" in operation:
            cause = REPAIR
        raise LaunchError(f"{operation}失败（退出码 {result.returncode}）。{cause}")
    return result.stdout.strip()


def verify_code(env: Path, wheel: Path) -> Path:
    interpreter = env / "Scripts" / "python.exe"
    if not interpreter.is_file():
        raise LaunchError("缺少已安装的 Python 3.12。" + REPAIR)
    try:
        site = env / "Lib" / "site-packages"
        with zipfile.ZipFile(wheel) as package:
            for name in package.namelist():
                if name.startswith("alphamosaic/") and not name.endswith("/"):
                    if (site / name).read_bytes() != package.read(name):
                        raise LaunchError("安装的 AlphaMosaic 文件与 wheel 不符。" + REPAIR)
    except (OSError, zipfile.BadZipFile) as exc:
        raise LaunchError("安装组件缺失或不可读。" + REPAIR) from exc
    return interpreter


def activated(path: Path, release: str) -> Path:
    try:
        pointer = path / "active.json"
        if pointer.resolve() != pointer:
            raise ValueError
        state = json.loads(pointer.read_bytes())
        if state["release"] != release or not re.fullmatch(r"[a-f0-9]{12}", state["env"]):
            raise ValueError
        env = path / state["env"]
        if env.resolve() != env:
            raise ValueError
        return env
    except (KeyError, ValueError, TypeError, OSError) as exc:
        raise LaunchError("环境索引无效。" + REPAIR) from exc


def prepare(base: Path, version: str, release: str, action: str) -> Path | None:
    # Never overwrite an existing environment. Switch one tiny pointer only
    # after installation succeeds. Distinct releases can be rolled back separately.
    key = version + "-" + release[:12]
    wheel = BUNDLE / f"alphamosaic-{version}-py3-none-any.whl"
    path = base / "versions" / key
    pointer = path / "active.json"
    with lock(base / "locks" / (key + ".lock"), 600) as acquired:
        if not acquired:
            raise LaunchError("安装仍在执行，请等待原窗口结束后再试。")
        if path.resolve() != path or path.is_symlink() or pointer.is_symlink():
            raise LaunchError("环境路径重定向，已保留原目录。请指定新的安装目录。")
        if action == "uninstall":
            if path.exists():
                activated(path, release)
                for state in (base / "locks").glob("*.json"):
                    with lock(state.with_suffix(".lock")) as idle:
                        if not idle and json.loads(state.read_bytes())["release"] == release:
                            raise LaunchError("终端仍在使用本版本。请先在原窗口按 Ctrl+C 停止。")
                retired = base / "retired" / (key + "-" + uuid4().hex[:12])
                if retired.resolve() != retired:
                    raise LaunchError("卸载备份路径存在重定向，保留当前版本。")
                retired.parent.mkdir(exist_ok=True)
                path.rename(retired)
                print(f"可恢复的卸载备份  {retired}", file=sys.stderr)
            log("本版本环境已移出使用目录。保留研究资料、其他版本及项目连接。")
            return None
        if pointer.exists() and action != "repair":
            return verify_code(activated(path, release), wheel)

        log("首次准备或修复环境。需要已缓存的依赖或联网下载，锁定 Python 3.12 与终端版本。")
        env = path / uuid4().hex[:12]
        env.mkdir(parents=True, exist_ok=False)
        interpreter = env / "Scripts" / "python.exe"
        uv_call(["venv", "--no-project", "--python", "3.12", str(env)], "创建隔离环境")
        install = ["pip", "install", "--python", str(interpreter)]
        uv_call([*install, "--require-hashes", "--only-binary", ":all:", "-r",
                 str(BUNDLE / "terminal.txt")], "安装锁定依赖")
        uv_call([*install, "--offline", "--no-deps", str(wheel)], "安装本地 wheel")
        uv_call(["pip", "check", "--offline", "--python", str(interpreter)], "uv pip check")
        verify_code(env, wheel)
        if pointer.exists():
            with (path / ("previous-" + uuid4().hex[:12] + ".json")).open("xb") as backup:
                backup.write(pointer.read_bytes())
        publish(pointer, {"env": env.name, "release": release})
        log("独立环境安装及依赖检查通过。")
        return interpreter


def available(port: int) -> bool:
    with socket.socket() as listener:
        if sys.platform == "win32":
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            listener.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def choose_port(requested: int | None) -> int:
    if requested is not None:
        if not 1 <= requested <= 65535:
            raise LaunchError("端口必须在 1 到 65535 之间。")
        if not available(requested):
            raise LaunchError("指定端口已占用。请去掉 --port 或指定其他端口。")
        return requested
    for port in range(8501, 8551):
        if available(port):
            if port != 8501:
                log(f"默认端口忙，改用本机端口 {port}。")
            return port
    raise LaunchError("默认端口均不可用，请用 terminal --port 指定空闲端口。")


def ready(port: int) -> bool:
    # A loopback-only HTTPConnection neither follows redirects nor consults a proxy.
    for path, expected in (("/_stcore/health", b"ok"), ("/", b'id="root"')):
        client = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
        try:
            client.request("GET", path)
            response = client.getresponse()
            body = response.read(65536).strip()
            if response.status != 200 or (body != expected if path != "/" else expected not in body):
                return False
        except (OSError, http.client.HTTPException):
            return False
        finally:
            client.close()
    return True


def show(port: int, no_browser: bool) -> None:
    url = f"http://127.0.0.1:{port}/"
    log(f"本地研究终端已就绪  {url}")
    if not no_browser and os.getenv("ALPHAMOSAIC_NO_BROWSER") != "1":
        try:
            if not webbrowser.open(url):
                log("浏览器未自动打开，请复制上方地址。")
        except (OSError, webbrowser.Error):
            log("浏览器未自动打开，请复制上方地址。")


def example(version: str, no_browser: bool) -> None:
    page = BUNDLE / f"alphamosaic-research-{version}.html"
    log("正在查看历史研究静态示例。要提交新研究，请双击 AlphaMosaic.cmd 打开本地终端。")
    print(page, flush=True)
    if not no_browser and os.getenv("ALPHAMOSAIC_NO_BROWSER") != "1":
        try:
            if not webbrowser.open(page.as_uri()):
                raise LaunchError("浏览器未能打开，请直接双击上面的 HTML 文件。")
        except (OSError, webbrowser.Error) as exc:
            raise LaunchError("浏览器未能打开，请直接双击上面的 HTML 文件。") from exc


def runtime_error(line: str) -> str:
    # uv, Streamlit and Python tracebacks can contain paths, request URLs or
    # untrusted report text. Only emit the exception type and allowlisted hints.
    match = re.match(r"^(\w+(?:Error|Exception)):", line, re.ASCII)
    if not match or match[1] not in {
        "ValueError", "TypeError", "KeyError", "AttributeError", "ValidationError",
        "FileNotFoundError", "PermissionError", "OSError", "RuntimeError", "TOMLDecodeError",
        "ImportError", "ModuleNotFoundError", "JSONDecodeError", "UnicodeDecodeError",
    }:
        return ""
    if "ALPHAMOSAIC" in line or "AlphaMosaic settings" in line or "TOML" in line:
        return match[1] + "。请检查研究目录中的 config.toml 及环境变量。"
    if match[1] == "ModuleNotFoundError":
        return "缺少运行依赖。" + REPAIR
    return match[1]


def session(python: Path, version: str, port: int | None, no_browser: bool, state: Path) -> int:
    """Gate browser opening on the actual installed ApplicationService and HTTP server."""
    command = [str(python), "-I", "-X", "utf8", str(BUNDLE / "session.py"), version]
    if port:
        command.append(str(port))
    responses: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=1)
    with subprocess.Popen(
        command, cwd=BUNDLE, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
    ) as process:
        def consume() -> None:
            assert process.stdout is not None
            for line in process.stdout:
                if line.startswith("AM_READY ") and responses.empty():
                    responses.put(json.loads(line.removeprefix("AM_READY ")))
                elif problem := runtime_error(line):
                    log(problem)

        reader = threading.Thread(target=consume, daemon=True)
        reader.start()
        try:
            deadline = time.monotonic() + 120
            while time.monotonic() < deadline:
                if not responses.empty() and (port is None or ready(port)):
                    report = responses.get_nowait()
                    if port is None:
                        print(json.dumps(report, indent=2, ensure_ascii=False))
                        return process.wait(timeout=10)
                    if process.poll() is not None:
                        break
                    print(f"代码  {report['code']}", file=sys.stderr)
                    print(f"数据源设置  {report['market_settings']['source']}", file=sys.stderr)
                    if item := report["latest_study"]:
                        print(f"最近研究  {item['run_id']}  {item['cutoff']}  {item['study_status']}",
                              file=sys.stderr)
                    else:
                        log("当前研究目录尚无已核验的市场报告。")
                    if report["unverified_reports"]:
                        log("部分报告未通过核验。请执行 doctor 查看对应编号。")
                    publish(state, {"release": RELEASE, "port": port})
                    log("保持本窗口运行。按 Ctrl+C 停止本次服务。")
                    show(port, no_browser)
                    return process.wait()
                if process.poll() is not None:
                    reader.join(2)
                    if responses.empty() or port:
                        break
                time.sleep(0.2)
            if process.poll() is None:
                raise LaunchError("两分钟内未通过数据和服务就绪检查，已停止本次启动。")
            raise LaunchError(f"启动检查失败（退出码 {process.returncode}）。" + REPAIR)
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)
            reader.join(2)


def terminal(base: Path, home: Path, python: Path, version: str, args: argparse.Namespace) -> int:
    name = digest(os.fsencode(os.path.normcase(str(home))))[:24]
    state = base / "locks" / (name + ".json")
    with lock(state.with_suffix(".lock")) as acquired:
        if acquired:
            publish(state, {"release": RELEASE, "port": None})
            try:
                return session(python, version, choose_port(args.port), args.no_browser, state)
            finally:
                publish(state, {"release": RELEASE, "port": None})
        log("已有终端正在运行或启动。正在核实同一研究目录的服务。")
        deadline = time.monotonic() + 125
        while time.monotonic() < deadline:
            if state.is_file():
                info = json.loads(state.read_bytes())
                if info["release"] != RELEASE:
                    raise LaunchError("该目录正在运行其他版本，请先在原窗口按 Ctrl+C 停止。")
                port = info["port"]
                if isinstance(port, int) and 1 <= port <= 65535 and ready(port):
                    show(port, args.no_browser)
                    return 0
            with lock(state.with_suffix(".lock")) as ended:
                if ended:
                    break
            time.sleep(0.4)
        raise LaunchError("已有窗口未通过就绪检查。请核对原窗口中的启动信息。")


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="AlphaMosaic local research, no broker execution")
    parser.add_argument("--offline", action="store_true", help="Only use cached installation files")
    commands = parser.add_subparsers(dest="action")
    commands.add_parser("example", help="Open the static historical example only").add_argument(
        "--no-browser", action="store_true", help="Print the local HTML path only",
    )
    for action in ("terminal", "doctor", "cli", "connect", "disconnect", "repair", "uninstall"):
        sub = commands.add_parser(action, add_help=action != "cli")
        if action not in ("repair", "uninstall"):
            sub.add_argument("--project", type=Path, help="Use this project's shared research home")
        if action == "terminal":
            sub.add_argument("--port", type=int)
            sub.add_argument("--no-browser", action="store_true")
        if action in ("connect", "disconnect"):
            sub.add_argument("--host", default="codex", choices=("codex", "claude", "opencode", "all"))
            if action == "connect":
                sub.add_argument("--compact", action="store_true", help="仅接入原生研究技能和 10 个工具")
        if action == "cli":
            sub.add_argument("-h", "--help", action="store_true", dest="cli_help")
            sub.add_argument("command", nargs=argparse.REMAINDER)
    parser.set_defaults(project=None, port=None, no_browser=False)
    args = parser.parse_args()
    args.action = args.action or "terminal"
    if args.action == "cli" and (args.cli_help or not args.command):
        args.command = ["--help"]
    return args


RELEASE = ""


def main() -> int:
    global LOG, RELEASE
    args = arguments()
    if sys.version_info[:2] != (3, 12):
        raise LaunchError("需要 Python 3.12。请使用 AlphaMosaic.cmd 启动。")
    if args.offline:
        os.environ["UV_OFFLINE"] = "1"
    local = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    base = Path(os.environ.get("ALPHAMOSAIC_WINDOWS_ROOT", local / "AlphaMosaic")).resolve()
    print(f"安装目录  {base}", file=sys.stderr)
    writable(base / "logs")
    LOG = base / "logs" / (datetime.now(UTC).strftime("%Y%m%d-%H%M%S-") + uuid4().hex[:10] + ".log")
    print(f"诊断日志  {LOG}", file=sys.stderr)
    version, RELEASE = read_release(BUNDLE)
    log(f"AlphaMosaic {version}  ·  Python {sys.version.split()[0]}  ·  {args.action}")
    if args.action == "example":
        example(version, args.no_browser)
        return 0
    project = (args.project or (base / "Research")).expanduser().resolve()
    shared = project_home(project)
    explicit = os.environ.get("ALPHAMOSAIC_HOME")
    home = Path(explicit).expanduser().resolve() if explicit else shared
    if args.action in ("connect", "disconnect"):
        if home != shared:
            raise LaunchError("ALPHAMOSAIC_HOME 与项目数据根不同。请先在本窗口取消该变量。")
        archive(BUNDLE)
        connector = BUNDLE / f"alphamosaic-agent-{version}.pyz"
        command = [sys.executable, "-I", "-X", "utf8", str(connector),
                   "--project", str(project), "--host", args.host]
        if args.action == "disconnect":
            command.append("--remove")
        elif args.compact:
            command.append("--compact")
        code = subprocess.call(command, cwd=BUNDLE)
        log(f"项目连接命令退出码 {code}。")
        return code
    if args.action not in ("repair", "uninstall"):
        print(f"研究目录  {home}", file=sys.stderr)
        if home != shared:
            log("使用显式 ALPHAMOSAIC_HOME，未自动选择 Codex 项目数据。")
        else:
            print(f"共享项目  {project}", file=sys.stderr)
        writable(home)
        os.environ["ALPHAMOSAIC_HOME"] = str(home)
        archive(BUNDLE)

    python = prepare(base, version, RELEASE, args.action)
    if python is None or args.action == "repair":
        return 0
    if args.action == "cli":
        code = subprocess.call([str(python), "-I", "-X", "utf8", "-m",
                                "alphamosaic.cli.app", *args.command])
        if code:
            log(f"研究命令退出码 {code}。请用 AlphaMosaic.cmd cli --help 核对命令。")
        return code
    if args.action == "doctor":
        print(uv_call(["--version"], "检查 uv"), file=sys.stderr)
        print(f"缓存  {uv_call(['cache', 'dir'], '检查 uv 缓存')}", file=sys.stderr)
        uv_call(["pip", "check", "--offline", "--python", str(python)], "uv pip check")
        log(f"完整性和依赖检查通过。默认端口 8501 {'可用' if available(8501) else '占用'}。")
        return session(python, version, None, True, base)
    return terminal(base, home, python, version, args)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        log("用户已停止。")
        raise SystemExit(130) from None
    except LaunchError as exc:
        log(str(exc))
        raise SystemExit(1) from None
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        log(f"{type(exc).__name__}。请检查目录、磁盘空间与配置，或运行 AlphaMosaic.cmd doctor。")
        raise SystemExit(1) from None
