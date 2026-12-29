# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Connect a workspace to the AlphaMosaic Skills and their isolated stdio servers."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path
from typing import Any

HOSTS = ("codex", "claude", "opencode")
NAME = "alphamosaic"
ROOT = Path(__file__).resolve().parent
SKILLS = "alphamosaic/native_skills/"
NATIVE = (NAME, "alphamosaic-archive", "alphamosaic-risk", "alphamosaic-review",
          "alphamosaic-lab", "alphamosaic-forward")
PROFILES = {NAME: "agent", "alphamosaic-evidence": "evidence", "alphamosaic-lab": "lab"}
# Codex filters the MCP child environment. Forward only uv's local runtime controls,
# by name, so an offline host can use its own cache without storing its paths.
CODEX_UV_ENV = ("UV_OFFLINE", "UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR", "UV_PYTHON_DOWNLOADS", "UV_LINK_MODE")


def endpoints(command: list[str], compact: bool) -> dict[str, list[str]]:
    """Keep the existing ten-tool command byte compatible, with isolated peer processes."""
    return {
        name: command if profile == "agent" else [*command, "--profile", profile]
        for name, profile in PROFILES.items() if not compact or name == NAME
    }


def valid_skill_path(relative: str) -> bool:
    name, _, member = relative.partition("/")
    return name in NATIVE and bool(re.fullmatch(
        r"SKILL\.md|agents/openai\.yaml|references/[a-z0-9-]+\.md", member
    ))


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def uv() -> str:
    executable = shutil.which("uv")
    if not executable:
        raise ValueError("Install uv from https://docs.astral.sh/uv/ and try again")
    return executable


def payload() -> tuple[str, bytes, bytes]:
    """Both source and release paths use the same wheel and exported base dependency lock."""
    if Path(__file__).name == '__main__.py':
        with zipfile.ZipFile(sys.argv[0]) as bundle:
            wheel, = (name for name in bundle.namelist() if name.endswith(".whl"))
            if not re.fullmatch(r"alphamosaic-[0-9.]+-py3-none-any\.whl", wheel):
                raise ValueError("Unexpected wheel filename")
            return wheel, bundle.read(wheel), bundle.read("requirements.txt")
    with tempfile.TemporaryDirectory() as output:
        subprocess.run([uv(), "build", "--wheel", "--out-dir", output], cwd=ROOT, check=True)
        path, = Path(output).glob("alphamosaic-*.whl")
        lock = subprocess.check_output([
            uv(), "export", "--locked", "--no-emit-project", "--no-dev", "--no-header",
            "--no-annotate", "--quiet",
        ], cwd=ROOT)
        return path.name, path.read_bytes(), lock.replace(b"\r\n", b"\n")


def build_bundle(target: Path) -> None:
    name, wheel, lock = payload()
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w") as out:
        for key, data in (("__main__.py", Path(__file__).read_bytes().replace(b"\r\n", b"\n")),
                          (name, wheel), ("requirements.txt", lock), ("LICENSE", (ROOT / "LICENSE").read_bytes())):
            info = zipfile.ZipInfo(key)
            info.create_system = 3
            out.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    print(f"{target}  sha256={digest(target.read_bytes())}")


def atomic(path: Path, content: bytes | None) -> None:
    if content is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stage:
        tmp = Path(stage.name)
        stage.write(content)
    try:
        if path.is_file():
            tmp.chmod(path.stat().st_mode & 0o777)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def runtime(data: Path, home: Path, bundle: tuple[str, bytes, bytes]) -> tuple[list[str], dict[str, bytes]]:
    name, wheel, lock = bundle
    cache = data / "mcp" / digest(wheel + lock)[:20]
    for file, content in ((cache / name, wheel), (cache / "requirements.txt", lock)):
        if file.exists():
            if file.read_bytes() != content:
                raise ValueError(f"Modified cached component at {file}")
        else:
            atomic(file, content)
    with zipfile.ZipFile(io.BytesIO(wheel)) as package:
        skills = {
            member[len(SKILLS):]: package.read(member) for member in package.namelist()
            if member.startswith(SKILLS) and not member.endswith("/")
        }
    if not all(valid_skill_path(key) for key in skills) or any(
        f"{name}/SKILL.md" not in skills for name in NATIVE
    ):
        raise ValueError("Missing or unexpected AlphaMosaic skill in wheel")
    command = [
        uv(), "run", "--no-config", "--no-project", "--no-env-file", "--isolated", "--python", "3.12",
        "--with-requirements", str(cache / "requirements.txt"), "--with", str(cache / name),
        "python", "-I", "-m", "alphamosaic.mcp.agent", "--home", str(home),
    ]
    return command, skills


def detect_opencode() -> str:
    exe = shutil.which("opencode")
    if exe:
        try:
            result = subprocess.run([exe, "--version"], text=True, timeout=10, capture_output=True)
            if re.search(r"(?m)^\s*(?:opencode\s+)?v?2\.", result.stdout):
                return "2"
        except (OSError, subprocess.TimeoutExpired):
            pass
    return "1"


def codex_config(text: str, commands: dict[str, list[str]]) -> str:
    config = tomllib.loads(text)
    for name in commands:
        if name in config.get("mcp_servers", {}):
            raise ValueError(f"Unmanaged [mcp_servers.{name}] already exists")
    blocks = []
    for name, command in commands.items():
        use_uv = Path(command[0]).stem.lower() == "uv"
        forwarding = f"env_vars = {json.dumps(CODEX_UV_ENV)}\n" if use_uv else ""
        blocks.append(
            f"[mcp_servers.{name}]\n"
            f"command = {json.dumps(command[0], ensure_ascii=False)}\n"
            f"args = {json.dumps(command[1:], ensure_ascii=False)}\n"
            f"{forwarding}"
            "startup_timeout_sec = 90\n"
            "tool_timeout_sec = 120\n"
        )
    block = "\n".join(blocks)
    result = text + ("\n" if text else "") + block
    config = tomllib.loads(result)["mcp_servers"]
    for name, command in commands.items():
        server = config[name]
        if [server["command"], *server["args"]] != command:
            raise ValueError("Invalid Codex stdio configuration")
    return result


# Preserve comments and all unrelated JSONC tokens when inserting the server.
_JSONC = re.compile(r'"(?:\\.|[^"\\])*"|//[^\r\n]*|/\*.*?\*/', re.S)


def json_plain(text: str) -> str:
    stripped = _JSONC.sub(lambda m: m[0] if m[0].startswith('"') else " " * len(m[0]), text)
    return re.sub(r'"(?:\\.|[^"\\])*"|,(?=\s*[}\]])',
                  lambda m: " " if m[0] == "," else m[0], stripped)


def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Duplicate JSON keys in host configuration")
    return dict(pairs)


def json_config(text: str, host: str, commands: dict[str, list[str]], version: str) -> str:
    text = text or "{}\n"
    plain = json_plain(text) if host == "opencode" else text
    raw = json.loads(plain, object_pairs_hook=unique_object)
    if not isinstance(raw, dict):
        raise ValueError("Expected a JSON object in host configuration")
    if host == "opencode":
        existing = raw.get("mcp", {})
        if not isinstance(existing, dict):
            raise ValueError("Expected an object at mcp")
        if version == "auto":
            version = ("2" if "servers" in existing else "1" if existing else detect_opencode())
        keys = ["mcp", "servers"] if version == "2" else ["mcp"]
        extra = {"timeout": 90000} if version == "1" else {}
        servers: dict[str, Any] = {
            name: {"type": "local", "command": command, **extra}
            for name, command in commands.items()
        }
    else:
        keys = ["mcpServers"]
        servers = {
            name: {"type": "stdio", "command": command[0], "args": command[1:]}
            for name, command in commands.items()
        }
    obj = raw
    pos = plain.index("{")
    decoder = json.JSONDecoder()
    while keys and keys[0] in obj:
        key = keys.pop(0)
        obj = obj[key]
        if not isinstance(obj, dict):
            raise ValueError(f"Expected an object at {key}")
        cursor = pos + 1
        while True:
            cursor += len(plain[cursor:]) - len(plain[cursor:].lstrip())
            found, end = decoder.raw_decode(plain, cursor)
            start = plain.index(":", end) + 1
            start += len(plain[start:]) - len(plain[start:].lstrip())
            if found == key:
                pos = start
                break
            _, end = decoder.raw_decode(plain, start)
            cursor = plain.index(",", end) + 1
    for key in reversed(keys):
        servers = {key: servers}
    for name in servers:
        if name in obj:
            raise ValueError(f"Unmanaged {host} server named {name} already exists")
    separator = "," if obj else "\n"
    obj.update(servers)
    addition = json.dumps(servers, ensure_ascii=False, indent=2)[1:-1].rstrip()
    result = text[:pos + 1] + addition + separator + text[pos + 1:]
    if json.loads(json_plain(result) if host == "opencode" else result) != raw:
        raise ValueError(f"Cannot safely merge {host} configuration")
    return result


def target(root: Path, relative: str) -> Path:
    path = root / relative
    if (not path.is_relative_to(root) or ".." in path.parts or path.is_symlink()
            or path.resolve() != path or (path.exists() and not path.is_file())):
        raise ValueError(f"Unsafe integration path {path}")
    return path


def connect(
    project: Path, hosts: set[str], data: Path, *, remove: bool = False, version: str = "auto", compact: bool = False,
) -> dict[str, Any]:
    project = project.expanduser().resolve()
    if not hosts or not hosts.issubset(HOSTS):
        raise ValueError("Expected recognized host names")
    key = digest(os.fsencode(os.path.normcase(str(project))))[:20]
    state_dir = data / "workspaces" / key
    state_path = state_dir / "connection.json"
    old_state = state_path.read_bytes() if state_path.is_file() else None
    state: dict[str, Any] = (json.loads(old_state) if old_state else
                             {"hosts": {}, "skills": {}, "project": str(project)})
    if not set(state["hosts"]).issubset(HOSTS):
        raise ValueError("Unexpected host in connection state")
    if Path(state["project"]) != project:
        raise ValueError("Connection belongs to a different workspace")
    if remove:
        hosts &= state["hosts"].keys()
        if not hosts:
            return {"status": "NOT_CONNECTED", "project": str(project)}
    else:
        # Upgrade active hosts together so shared skills match their available servers.
        hosts = hosts | state["hosts"].keys()
    command: list[str]
    skills: dict[str, bytes]
    command, skills = ([], {}) if remove else runtime(data, state_dir / "research", payload())
    commands = endpoints(command, compact)
    if not remove:
        state["servers"] = list(commands)
        if compact:
            skills = {path: value for path, value in skills.items() if path.startswith(NAME + "/")}
    changes: dict[Path, tuple[bytes | None, bytes | None]] = {}
    for host in sorted(hosts):
        files = {"codex": ".codex/config.toml", "claude": ".mcp.json", "opencode": "opencode.json"}
        if host == "opencode" and (project / "opencode.jsonc").is_file():
            files[host] = "opencode.jsonc"
        prior = state["hosts"].get(host)
        relative = prior["path"] if prior else files[host]
        if relative not in {files[host], "opencode.json" if host == "opencode" else files[host]}:
            raise ValueError("Unexpected connection target")
        path = target(project, relative)
        old = path.read_bytes() if path.exists() else None
        source = old
        if prior:
            addition = prior["insert"].encode()
            if old is None or old.count(addition) != 1:
                raise ValueError(f"Managed entry edited in {path}, preserving your changes")
            source = old.replace(addition, b"", 1)
            if source == b"{}\n" and host != "codex" and prior["empty"]:
                source = b""
            if not source and prior["created"]:
                source = None
        if remove:
            desired = source
            if source:
                decoded = source.decode("utf-8-sig")
                if host == "codex":
                    tomllib.loads(decoded)
                else:
                    json.loads(json_plain(decoded) if host == "opencode" else decoded)
            del state["hosts"][host]
        else:
            original = (source or b"").decode("utf-8-sig")
            rendered = (codex_config(original, commands) if host == "codex"
                        else json_config(original, host, commands, version))
            base = original if host == "codex" or original else "{}\n"
            start = next((i for i, (a, b) in enumerate(zip(base, rendered, strict=False)) if a != b), len(base))
            insert = rendered[start:start + len(rendered) - len(base)]
            if not insert or rendered.replace(insert, "", 1) != base:
                raise ValueError(f"Unexpected config merge for {host}")
            state["hosts"][host] = {"path": relative, "insert": insert, "created": source is None,
                                    "empty": not original}
            desired = rendered.encode("utf-8-sig" if (source or b"").startswith(b"\xef\xbb\xbf") else "utf-8")
        if old != desired:
            changes[path] = (old, desired)

    live = set(state["hosts"])
    roots = set()
    if live & {"opencode", "codex"}:
        roots.add(".agents/skills")
    if "claude" in live:
        roots.add(".claude/skills")
    wanted = {f"{root}/{name}": content for root in roots for name, content in skills.items()}
    for relative in sorted(set(wanted) | set(state["skills"])):
        if (not relative.startswith((".agents/skills/", ".claude/skills/"))
                or not valid_skill_path(relative.split("/", 2)[2])):
            raise ValueError("Unexpected skill path")
        if remove and any(relative.startswith(root + "/") for root in roots):
            continue
        path = target(project, relative)
        old = path.read_bytes() if path.exists() else None
        if old is not None and digest(old) != state["skills"].get(relative):
            raise ValueError(f"Preserving existing skill file {path}")
        desired = wanted.get(relative)
        if desired is None:
            state["skills"].pop(relative, None)
        else:
            state["skills"][relative] = digest(desired)
        if old != desired:
            changes[path] = (old, desired)

    if not remove:
        location = os.environ.get("ALPHAMOSAIC_ARCHIVE")
        if location:
            root = Path(location)
            if not root.is_absolute() or not root.is_dir():
                raise ValueError("ALPHAMOSAIC_ARCHIVE must be an existing absolute directory")
            file = state_dir / "research" / "archive.txt"
            value = (str(root.resolve()) + "\n").encode("utf-8")
            if file.exists() and file.read_bytes() != value:
                raise ValueError("Archive location differs. Preserving the existing research home.")
            if not file.exists():
                changes[file] = (None, value)
        for endpoint in commands.values():
            subprocess.run([*endpoint, "--probe"], cwd=data, check=True, timeout=300)
    encoded = json.dumps(state, ensure_ascii=False, sort_keys=True, indent=2).encode() if live else None
    if encoded != old_state:
        changes[state_path] = (old_state, encoded)
    done = []
    try:
        for path, (old, desired) in changes.items():
            if (path.read_bytes() if path.exists() else None) != old:
                raise ValueError(f"Concurrent change in {path}")
            atomic(path, desired)
            done.append(path)
    except BaseException:
        for path in reversed(done):
            atomic(path, changes[path][0])
        raise
    return {"status": "DISCONNECTED" if remove else "CONNECTED", "hosts": sorted(live),
            "project": str(project), "research_home": str(state_dir / "research"),
            "servers": state.get("servers", [NAME]) if live else [],
            "skills": sorted({path.split("/")[2] for path in state["skills"]}),
            "changed": [str(path.relative_to(project)) for path in done if path.is_relative_to(project)]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", choices=(*HOSTS, "all"), default="all")
    parser.add_argument("--project", type=Path, default=Path.cwd(), help="Workspace to open in your IDE")
    parser.add_argument("--opencode-version", choices=["1", "2", "auto"], default="auto")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--compact", action="store_true", help="Install only alphamosaic and its 10 tools on connected hosts")
    mode.add_argument("--remove", action="store_true", help="Disconnect managed entries and keep research")
    if Path(__file__).name != '__main__.py':
        parser.add_argument("--build-bundle", type=Path, help="Build a standalone connector archive")
    args = parser.parse_args()
    if getattr(args, "build_bundle", None):
        build_bundle(args.build_bundle)
        return
    hosts: set[str] = set(HOSTS) if args.host == "all" else {args.host}
    try:
        result = connect(args.project, hosts, Path.home() / ".alphamosaic" / "ide",
                         remove=args.remove, version=args.opencode_version, compact=args.compact)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"AlphaMosaic: {exc}\n")
    print(json.dumps(result, ensure_ascii=not sys.stdout.isatty(), indent=2))


if __name__ == "__main__":
    main()
