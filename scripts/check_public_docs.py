"""Offline checks for the public documentation, including GitHub's case-sensitive paths."""

from __future__ import annotations

import posixpath
import re
import sys
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
READMES = ("README.md", "README.zh-CN.md")
PAGES = (
    *READMES,
    "docs/guide.md",
    "docs/guide.zh-CN.md",
    "docs/research-walkthrough.md",
    "docs/README.md",
    "docs/reference/nvda-stress.md",
    "docs/reference/selection-study.md",
    "docs/reference/selection-protocol.md",
    "docs/reference/STRATEGY_GUIDE.md",
    "docs/reference/TESTING.md",
    "docs/releases/v0.6.0.md",
    "docs/releases/v0.8.0.md",
    "docs/agent-suite.md",
    "site/index.html",
    "docs/reference/archive-guide.md",
    "docs/reference/project-comparison.md",
    "docs/reference/windows-launcher.md",
    "docs/reference/legacy-attribution.md",
    "docs/reference/active-attribution.md",
    "docs/reference/inference.md",
    "docs/reference/adapters-070.md",
    "docs/package.md",
    *(p.relative_to(ROOT).as_posix() for p in sorted(ROOT.glob("skills/*/SKILL.md"))),
    *(p.relative_to(ROOT).as_posix() for p in sorted(ROOT.glob("plugins/alphamosaic/skills/*/SKILL.md"))),
    "CONTRIBUTING.md",
    "ARCHITECTURE.md",
    "SECURITY.md",
    "CURRENT_STATE.md",
    "NEXT_STEPS.md",
)
ART = ("docs/assets/alpha-mosaic-mark.svg", "docs/assets/slippage-study.svg")
RELEASES = "https://github.com/SiriZhao/alpha-mosaic/releases/download/"
BUNDLE = re.compile(r"alphamosaic-agent-[\w.+-]+\.pyz\b")
# Inline links and images, reference definitions, and HTML badges used on GitHub.
LINK = re.compile(
    r"(?:\]\(\s*|^ {0,3}\[[^\]\n]+\]:\s*)(?:<([^>]+)>|([^\s)]+))"
    r'|<(?:a|img|source)\b[^>]*?\b(?:href|src)\s*=\s*["\']([^"\']+)["\']',
    re.IGNORECASE | re.MULTILINE,
)


def links(text: str) -> set[str]:
    visible = re.sub(r"<!--.*?-->|```.*?```|~~~.*?~~~|`[^`\n]+`", "", text, flags=re.DOTALL)
    return {angle or plain or html for angle, plain, html in LINK.findall(visible)}


def local_target_exists(page: str, url: str) -> bool:
    parts = urlsplit(url)
    if parts.scheme or parts.netloc or not parts.path:
        return True
    path = unquote(parts.path)
    target = posixpath.normpath(posixpath.join(posixpath.dirname(page), path)).lstrip("/")
    current = ROOT
    for name in Path(target).parts:
        # Checking the directory entry also catches wrong capitalization on Windows.
        if not current.is_dir() or name not in {child.name for child in current.iterdir()}:
            return False
        current /= name
    return current.exists()


def artifacts(version: str) -> set[str]:
    names = {
        f"alphamosaic-agent-{version}.pyz", f"SHA256SUMS-{version}.txt",
        f"alphamosaic-research-{version}.html", f"alphamosaic-{version}.tar.gz",
        f"alphamosaic-{version}-py3-none-any.whl",
    }
    if version != "0.6.0":
        names.update({f"alphamosaic-windows-{version}.zip", f"alphamosaic-plugin-{version}.zip"})
    return {f"{RELEASES}v{version}/{name}" for name in names}


def check() -> list[str]:
    version = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["version"]
    bundle = f"alphamosaic-agent-{version}.pyz"
    downloads = artifacts(version)
    quickstart = {url for url in downloads if not url.endswith((".whl", ".tar.gz"))}
    errors = []
    for page in PAGES:
        path = ROOT / page
        if not path.is_file():
            errors.append(f"{page}: missing document")
            continue
        text = path.read_text("utf-8")
        targets = links(text)
        legacy = page == "docs/releases/v0.6.0.md"
        allowed = artifacts("0.6.0") if legacy else downloads
        if page in READMES and (bundle not in text or "AlphaMosaic.cmd" not in text):
            errors.append(f"{page}: missing current local installation path for {version}")
        required = quickstart if page in (*READMES, "site/index.html") else set()
        if page == f"docs/releases/v{version}.md" or legacy:
            required = allowed
        for missing in sorted(required - targets):
            errors.append(f"{page}: missing download link {missing}")
        for url in sorted(targets):
            if not local_target_exists(page, url):
                errors.append(f"{page}: broken relative link {url}")
            if url.startswith(RELEASES) and url not in allowed:
                errors.append(f"{page}: unexpected release URL {url}")
        # Include command examples here, even though they are excluded from link checks.
        expected = {"alphamosaic-agent-0.6.0.pyz"} if legacy else {bundle}
        for filename in sorted(set(BUNDLE.findall(text)) - expected):
            errors.append(f"{page}: expected {bundle}, found {filename}")
    for asset in ART:
        try:
            svg = ET.parse(ROOT / asset).getroot()
            if svg.tag != "{http://www.w3.org/2000/svg}svg":
                errors.append(f"{asset}: expected an SVG document")
        except (OSError, ET.ParseError) as exc:
            errors.append(f"{asset}: {exc}")
    return errors


if __name__ == "__main__":
    problems = check()
    if problems:
        print("\n".join(problems), file=sys.stderr)
        raise SystemExit(1)
    print(f"Verified {len(PAGES)} public pages, connector links and {len(ART)} SVG files offline.")
