"""Build the two static GitHub Pages entry points from the offline research demo."""

import html
import re
import shutil
import xml.etree.ElementTree as ET
from argparse import ArgumentParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
URL = "https://sirizhao.github.io/alpha-mosaic/"
ZH = URL + "zh/"
PAGES = {"en": URL, "zh-CN": ZH, "x-default": URL}
TITLE = "AlphaMosaic | 开源美股分析、组合风险与 AI Agent 量化回测"
DESCRIPTION = "开源美股选股、组合风险分析与量化回测工具。免安装体验标普 500 历史回测，用六个 Skills 和三个本地 MCP 服务接入 Codex、Claude Code 或 OpenCode。"


def translate(source: str) -> str:
    """Translate text-only elements, retaining English for offline language switching."""
    def leaf(match: re.Match[str]) -> str:
        zh, en = match.groups()
        english = html.escape(html.unescape(en), quote=True)
        chinese = html.escape(html.unescape(zh), quote=False)
        return f'data-en="{english}" data-zh="{zh}">{chinese}<'

    page, count = re.subn(r'data-zh="([^"]*)">([^<]*)<', leaf, source)
    if not count or count != source.count('data-zh="'):
        raise ValueError("Expected text-only elements ending with data-zh")
    replacements = {
        '<html lang="en">': '<html lang="zh-CN">',
        'id="lang" class="flex" lang="zh-CN"': 'id="lang" class="flex" lang="en"',
        "<span>中文</span>": "<span>English</span>",
        f'rel="canonical" href="{URL}"': f'rel="canonical" href="{ZH}"',
        f'"url":"{URL}"': f'"url":"{ZH}"',
        "/docs/guide.md": "/docs/guide.zh-CN.md",
    }
    for old, new in replacements.items():
        if old not in page:
            raise ValueError(f"Missing site marker {old!r}")
        page = page.replace(old, new)
    page, count = re.subn(r"<title>[^<]+</title>", f"<title>{TITLE}</title>", page)
    if count != 1 or TITLE not in source:
        raise ValueError("Keep the HTML and interactive titles aligned")
    for key, content in {
        "description": DESCRIPTION,
        "og:title": TITLE,
        "og:description": "如果不选英伟达，还能跑赢标普 500 吗？切换五个历史情景，再让 AI Agent 检查自己的自选股。",
        "og:locale": "zh_CN",
        "og:url": ZH,
        "og:image": URL + "preview-zh.png",
        "og:image:alt": "AlphaMosaic · 开源美股研究与回测，用 AI Agent 验证假设",
    }.items():
        attr = "property" if key.startswith("og:") else "name"
        prefix = f'<meta {attr}="{key}" content="'
        page, count = re.subn(re.escape(prefix) + '[^"]*"', prefix + html.escape(content) + '"', page)
        if count != 1:
            raise ValueError(f"Expected one metadata field for {key}")
    return page


def build(out: Path) -> None:
    source = ROOT / "site/index.html"
    chinese = translate(source.read_text("utf-8"))
    out.mkdir(parents=True, exist_ok=False)
    (out / "zh").mkdir()
    shutil.copyfile(source, out / "index.html")
    (out / "zh/index.html").write_text(chinese, encoding="utf-8", newline="\n")
    for name in ("preview.png", "preview-zh.png"):
        shutil.copyfile(ROOT / "docs/assets" / name, out / name)
    sitemap = ET.Element("urlset", {
        "xmlns": "http://www.sitemaps.org/schemas/sitemap/0.9",
        "xmlns:xhtml": "http://www.w3.org/1999/xhtml",
    })
    for url in (URL, ZH):
        entry = ET.SubElement(sitemap, "url")
        ET.SubElement(entry, "loc").text = url
        for lang, link in PAGES.items():
            ET.SubElement(entry, "xhtml:link", rel="alternate", hreflang=lang, href=link)
    ET.indent(sitemap)
    ET.ElementTree(sitemap).write(out / "sitemap.xml", encoding="utf-8", xml_declaration=True)


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--output", type=Path, required=True)
    build(cli.parse_args().output)
