"""Render share art from the site's own vector mark and mosaic in local Chromium."""

from argparse import ArgumentParser
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
STYLE = """
body {width:1280px;height:640px;overflow:hidden;background:radial-gradient(ellipse at 80% 55%,#142847,#0b1224 60%)}
#top, main > section,footer, .skip {display:none!important}
main > section.hero {width:100%;height:640px;padding:0 72px;display:grid!important;grid-template-columns:56% 44%}
.hero .art {width:116%;margin-left:-8%}
.brand {letter-spacing:-3.3px;font-size:66px;gap:19px}
.brand svg {width:76px;height:60px}
.brand small {display:none}
.hero .eyebrow {font-size:18px;letter-spacing:2.3px;margin:65px 0 18px}
.hero h1, :lang(zh) .hero h1 {font-size:52px;font-weight:640;line-height:1.13;letter-spacing:-.04em;margin:0}
.hero h1 em {font-size:1.06em}
.hero .hosts {border-top:1px solid #395171;padding-top:27px;margin-top:62px;font-size:22px;gap:21px}
.hero-copy {padding-bottom:2px}
.hero-copy .actions, .hero-copy .lede {display:none}
"""


def render(out: Path) -> None:
    out.mkdir(exist_ok=True, parents=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 640}, reduced_motion="reduce")
        page.goto((ROOT / "site/index.html").as_uri())
        page.add_style_tag(content=STYLE)
        page.evaluate("""() => {
          const copy = document.querySelector('.hero-copy');
          copy.prepend(document.querySelector('.brand').cloneNode(true));
        }""")
        for name, title, sub in [
            ("preview", "Research US stocks.", "Backtest with AI agents."),
            ("preview-zh", "开源美股研究与回测", "用 AI Agent 验证假设"),
        ]:
            zh = name.endswith("-zh")
            page.evaluate("""([lang, line1, line2]) => {
               document.documentElement.lang = lang;
               document.querySelector('h1 span').textContent = line1;
               document.querySelector('h1 em').textContent = line2;
            }""", ["zh-CN" if zh else "en", title, sub])
            file = out / (name + ".png")
            page.screenshot(path=file)
            if file.stat().st_size >= 1_000_000:
                raise ValueError(f"Preview exceeds one MB: {name}")
        browser.close()


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--output", required=True, type=Path)
    render(cli.parse_args().output)
