"""Build a matched seven-file GitHub release in a new directory. Does not publish."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import zipfile
from pathlib import Path, PurePosixPath

from build_windows import build as build_windows
from validate_plugin import REQUIRED_SKILLS

ROOT = Path(__file__).resolve().parents[1]
NATIVE = {"alphamosaic", "alphamosaic-review", "alphamosaic-risk", "alphamosaic-archive",
          "alphamosaic-lab", "alphamosaic-forward"}
WINDOWS = {"AlphaMosaic.cmd", "launcher.py", "session.py", "terminal.txt", "uv.lock", "LICENSE",
           "release.json"}
PLUGIN = {"plugin.json", "mcp.json", "LICENSE", *(f"skills/{s}/SKILL.md" for s in REQUIRED_SKILLS)}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def version() -> str:
    release = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["version"]
    if not re.fullmatch(r"\d+\.\d+\.\d+", release):
        raise ValueError("Expected a numeric release version")
    return release


def archive(target: Path, name: str, payload: dict[str, bytes]) -> None:
    with zipfile.ZipFile(target, "x") as output:
        for key, data in sorted(payload.items()):
            info = zipfile.ZipInfo(name + "/" + key)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            output.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)


def unpack(blob: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        if z.testzip() or len(z.namelist()) != len(set(z.namelist())):
            raise ValueError("Corrupt zip or duplicate member")
        return {key: z.read(key) for key in z.namelist()}


def verify(directory: Path) -> dict[str, str]:
    v = version()
    wheel = f"alphamosaic-{v}-py3-none-any.whl"
    connector = f"alphamosaic-agent-{v}.pyz"
    html = f"alphamosaic-research-{v}.html"
    windows = f"alphamosaic-windows-{v}.zip"
    plugin = f"alphamosaic-plugin-{v}.zip"
    source = f"alphamosaic-{v}.tar.gz"
    checksum = f"SHA256SUMS-{v}.txt"
    names = {wheel, connector, html, windows, plugin, source}
    if {f.name for f in directory.iterdir()} != names | {checksum}:
        raise ValueError("Unexpected release files")
    if any(p.is_symlink() or not p.is_file() for p in directory.iterdir()):
        raise ValueError("Release members must be regular files")
    assets = {name: (directory / name).read_bytes() for name in sorted(names)}
    hashes = {name: digest(blob) for name, blob in assets.items()}
    if (directory / checksum).read_bytes() != sums(hashes):
        raise ValueError("Release checksum mismatch")
    if assets[html] != (ROOT / "site/index.html").read_bytes():
        raise ValueError("Offline page differs from the site")
    app = unpack(assets[wheel])
    bundle = unpack(assets[connector])
    desktop = unpack(assets[windows])
    portable = unpack(assets[plugin])
    if set(bundle) != {wheel, "__main__.py", "requirements.txt", "LICENSE"} or bundle[wheel] != assets[wheel]:
        raise ValueError("Unexpected connector contents or wheel mismatch")
    if bundle["__main__.py"] != (ROOT / "install.py").read_bytes().replace(b"\r\n", b"\n"):
        raise ValueError("Stale connector")
    if set(desktop) != {"Windows/" + name for name in WINDOWS | {wheel, connector, html}}:
        raise ValueError("Unexpected Windows contents")
    manifest = json.loads(desktop["Windows/release.json"])
    expected = {key[8:]: digest(blob) for key, blob in desktop.items() if key != "Windows/release.json"}
    if manifest != {"version": v, "sha256": expected} or any(
        desktop["Windows/" + key] != assets[key] for key in (wheel, connector, html)
    ):
        raise ValueError("Windows manifest or bundled artifacts differ")
    if set(portable) != {"alphamosaic/" + name for name in PLUGIN}:
        raise ValueError("Unexpected portable plugin contents")
    if json.loads(portable["alphamosaic/plugin.json"])["version"] != v:
        raise ValueError("Plugin version mismatch")
    for name in PLUGIN - {"LICENSE"}:
        if portable["alphamosaic/" + name] != app["alphamosaic/agent_package/" + name]:
            raise ValueError("Wheel and plugin differ")
    native = "alphamosaic/native_skills/"
    copied = {key[len(native):] for key in app if key.startswith(native)}
    expected_native = {f"{skill}/{file}" for skill in NATIVE for file in ("SKILL.md", "agents/openai.yaml")}
    expected_native |= {f"alphamosaic/references/{name}.md" for name in ("challenge", "evidence", "review")}
    if copied != expected_native or any(
        app[native + key] != (ROOT / "skills" / key).read_bytes() for key in copied
    ):
        raise ValueError("Wheel and native Skills differ")
    with tarfile.open(directory / source, "r:gz") as tar:
        seen = set()
        for member in tar:
            key = PurePosixPath(member.name)
            if (not member.isfile() or "\\" in member.name or ".." in key.parts
                    or key.parts[0] != f"alphamosaic-{v}" or key in seen):
                raise ValueError("Unexpected source archive member")
            seen.add(key)
            local = ROOT.joinpath(*key.parts[1:])
            if key.name == "PKG-INFO" and len(key.parts) == 2:
                continue
            file = tar.extractfile(member)
            if file is None or not local.is_file() or file.read() != local.read_bytes():
                raise ValueError(f"Source file differs: {key}")
        if not all(PurePosixPath(f"alphamosaic-{v}", p) in seen for p in (
            "install.py", "uv.lock", "src/alphamosaic/ui/agent_workspace.py", "scripts/build_release.py",
            "docs/agent-suite.md", "site/index.html", "windows/AlphaMosaic.cmd",
        )):
            raise ValueError("Incomplete source archive")
    return hashes


def sums(hashes: dict[str, str]) -> bytes:
    return "".join(f"{hashes[key]}  {key}\n" for key in sorted(hashes)).encode("ascii")


def build(output: Path) -> dict[str, str]:
    v = version()
    if output.exists():
        raise FileExistsError("Use a new output directory")
    with tempfile.TemporaryDirectory() as temp:
        dist = Path(temp) / "dist"
        subprocess.run(["uv", "lock", "--check"], cwd=ROOT, check=True)
        subprocess.run(["uv", "build", "--out-dir", dist], cwd=ROOT, check=True)
        connector = dist / f"alphamosaic-agent-{v}.pyz"
        subprocess.run([sys.executable, "install.py", "--build-bundle", connector], cwd=ROOT, check=True)
        desktop = Path(temp) / "Windows"
        members = build_windows(dist, desktop)
        stage = Path(temp) / "release"
        stage.mkdir()
        for key in (f"alphamosaic-{v}.tar.gz", f"alphamosaic-{v}-py3-none-any.whl", connector.name):
            shutil.copyfile(dist / key, stage / key)
        shutil.copyfile(ROOT / "site/index.html", stage / f"alphamosaic-research-{v}.html")
        archive(stage / f"alphamosaic-windows-{v}.zip", "Windows", {
            key: (desktop / key).read_bytes() for key in members
        })
        archive(stage / f"alphamosaic-plugin-{v}.zip", "alphamosaic", {
            key: (ROOT / ("LICENSE" if key == "LICENSE" else f"plugins/alphamosaic/{key}")).read_bytes()
            for key in PLUGIN
        })
        hashes = {p.name: digest(p.read_bytes()) for p in stage.iterdir()}
        (stage / f"SHA256SUMS-{v}.txt").write_bytes(sums(hashes))
        verify(stage)
        shutil.copytree(stage, output)
    return verify(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    operation = parser.add_mutually_exclusive_group(required=True)
    operation.add_argument("--output", type=Path)
    operation.add_argument("--verify", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.verify) if args.verify else build(args.output), indent=2))
