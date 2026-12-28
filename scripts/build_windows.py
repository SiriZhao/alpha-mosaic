"""Assemble the Windows launcher from the *same* release wheel and connector."""

import argparse
import hashlib
import json
import re
import subprocess
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def exported(root: Path, *extra: str) -> bytes:
    return subprocess.check_output([
        "uv", "export", "--locked", "--no-dev", *extra, "--no-emit-project",
        "--no-header", "--no-annotate", "--quiet", "--no-config",
    ], cwd=root).replace(b"\r\n", b"\n")


def build(dist: Path, output: Path, root: Path = ROOT) -> dict[str, str]:
    version = tomllib.loads((root / "pyproject.toml").read_text("utf-8"))["project"]["version"]
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("Expected a numeric release version")
    wheel = dist / f"alphamosaic-{version}-py3-none-any.whl"
    connector = dist / f"alphamosaic-agent-{version}.pyz"
    payload = {p.name: p.read_bytes() for p in (wheel, connector, root / "uv.lock", root / "LICENSE")}
    page = (root / "site" / "index.html").read_bytes()
    if not page.lower().startswith(b"<!doctype html>") or b"const selectionData = " not in page:
        raise ValueError("Bundled historical example missing")
    payload[f"alphamosaic-research-{version}.html"] = page
    with zipfile.ZipFile(connector) as bundle:
        if (bundle.testzip() or [n for n in bundle.namelist() if n.endswith(".whl")] != [wheel.name]
                or bundle.read(wheel.name) != payload[wheel.name]):
            raise ValueError("Connector and desktop must contain the identical wheel")
        if ("__main__.py" not in bundle.namelist()
                or bundle.read("requirements.txt") != exported(root)):
            raise ValueError("Connector must use the supplied lock")
    with zipfile.ZipFile(wheel) as package:
        if package.testzip() or "alphamosaic/ui/app.py" not in package.namelist():
            raise ValueError("Corrupt or incomplete terminal wheel")
    for name in ("AlphaMosaic.cmd", "launcher.py", "session.py"):
        content = (root / "windows" / name).read_bytes().replace(b"\r\n", b"\n")
        payload[name] = content.replace(b"\n", b"\r\n") if name.endswith(".cmd") else content
    payload["terminal.txt"] = exported(root, "--extra", "terminal")
    if b"--hash=sha256:" not in payload["terminal.txt"] or b"streamlit==" not in payload["terminal.txt"]:
        raise ValueError("Hashed terminal dependency export missing")
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in payload.items()}
    payload["release.json"] = (json.dumps(
        {"version": version, "sha256": hashes}, indent=2, sort_keys=True,
    ) + "\n").encode()
    output.mkdir(parents=True, exist_ok=False)
    for name, data in payload.items():
        with (output / name).open("xb") as handle:
            handle.write(data)
    hashes["release.json"] = hashlib.sha256(payload["release.json"]).hexdigest()
    return hashes


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=ROOT / "dist")
    parser.add_argument("--output", type=Path, required=True, help="A new directory")
    args = parser.parse_args()
    print(json.dumps(build(args.dist, args.output), indent=2, sort_keys=True))
