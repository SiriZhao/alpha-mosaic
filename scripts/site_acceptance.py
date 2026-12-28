"""Test the static project page on desktop and phone, without a model or market request."""

import argparse
import csv
import json
import tomllib
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["version"]
SKILLS = ["alphamosaic", "alphamosaic-risk", "alphamosaic-review", "alphamosaic-lab",
          "alphamosaic-archive", "alphamosaic-forward"]


def check_cases(page: Page, language: str, width: int, out: Path) -> None:
    with (ROOT / "docs/reference/nvda-stress.csv").open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == page.locator("[data-scenario]").count() == 5
    for row in rows:
        button = page.locator(f'[data-scenario="{row["scenario"]}"]')
        button.click()
        assert button.get_attribute("aria-pressed") == "true"
        assert page.locator('[data-scenario][aria-pressed="true"]').count() == 1
        gap = float(row["gap_pp"])
        assert abs(float(row["cagr_pct"]) - float(row["sptr_cagr_pct"]) - gap) < 0.00002
        assert button.get_attribute("data-gap") == row["gap_pp"]
        assert button.locator("b").inner_text().replace("−", "-") == f"{gap:+.3f}"
        assert button.inner_text().startswith(row["one_way_bp"] + " bp")
        assert ("NVDA" in button.inner_text()) == (row["direct_exclusion"] == "NVDA")
        for element, column in (("net", "cagr_pct"), ("dd", "max_drawdown_pct")):
            assert button.get_attribute("data-" + element) == row[column]
            value = page.locator("#stress-" + element).inner_text().replace("−", "-")
            assert value == f"{float(row[column]):.2f}%"
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        if row["scenario"] == "drop_1" and width in (390, 1366):
            page.locator("#stress").screenshot(path=out / f"stress-{language}-{width}.png")
    page.locator('[data-scenario="base"]').click()


def audit(page: Page, language: str, width: int, out: Path) -> None:
    if page.locator("html").get_attribute("lang") != language:
        page.locator("#lang").click()
    assert page.locator("html").get_attribute("lang") == language
    page.evaluate("window.scrollTo(0,0)")
    if width in (390, 1366):
        page.screenshot(path=out / f"home-{language}-{width}.png")
    check_cases(page, language, width, out)
    assert len(page.locator("[data-skill]").all()) == len(SKILLS)
    for i, name in enumerate(SKILLS):
        button = page.locator(f'[data-skill="{i}"]')
        button.click()
        assert button.get_attribute("aria-pressed") == "true"
        assert page.locator("#skill-name").inner_text() == name
        assert page.locator("#skill-doc").get_attribute("href") == (
            f"https://github.com/SiriZhao/alpha-mosaic/blob/v{VERSION}/skills/{name}/SKILL.md"
        )
        assert len(page.locator("#skill-prompt").inner_text()) > 10
        assert page.locator('[data-server][data-used="yes"]').count() >= 1
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (width, language, name)
        if i == 3 and width in (390, 1366):
            page.locator("#skills").screenshot(path=out / f"skills-{language}-{width}.png")
    for client, prefix in (("claude", "/"), ("opencode", "使用 " if language == "zh-CN" else "Use the "), ("codex", "$")):
        page.locator("#prompt-host").select_option(client)
        prompt = page.locator("#skill-prompt").text_content()
        assert prompt and prompt.startswith(prefix + SKILLS[-1])
        assert page.locator("#command").inner_text().endswith("--host " + client)
        page.locator("#copy-skill").click()
        assert page.evaluate("window.lastCopy") == prompt
    returns = []
    for cost in [5, 10]:
        page.locator(f'[data-cost="{cost}"]').click()
        returns.append(page.locator("#return").inner_text())
    assert returns[0] != returns[1]
    cases = page.locator("#case-group")
    for i in range(cases.locator("option").count()):
        cases.select_option(index=i)
        assert "%" in page.locator("#case-net").inner_text()
        assert "NaN" not in page.locator("#selection").inner_text()
    for host in ("all", "claude", "opencode", "codex"):
        page.locator(f'[data-host="{host}"]').click()
        for compact in (True, False):
            page.locator("#compact").set_checked(compact)
            command = f"uv run --no-project --python 3.12 python alphamosaic-agent-{VERSION}.pyz --host {host}"
            assert page.locator("#command").inner_text() == command + (" --compact" if compact else "")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    if width in (390, 1366):
        page.locator("#connect").screenshot(path=out / f"connect-{language}-{width}.png")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--page", type=Path, default=ROOT / "site/index.html")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    checks = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for width in (1366, 390, 320, 768):
            page = browser.new_page(viewport={"width": width, "height": 865}, reduced_motion="reduce")
            page.set_default_timeout(6000)
            errors: list[str] = []
            page.on("pageerror", lambda error, log=errors: log.append(str(error)))
            page.on("request", lambda req, log=errors: log.append(req.url) if req.url.startswith("http") else None)
            page.add_init_script("""Object.defineProperty(navigator, "clipboard", {
                value: {writeText: async text => {window.lastCopy = text}}
            })""")
            page.goto(args.page.resolve().as_uri())
            zh = args.page.parent.name == "zh"
            assert page.locator("html").get_attribute("lang") == ("zh-CN" if zh else "en")
            canonical = "https://sirizhao.github.io/alpha-mosaic/" + ("zh/" if zh else "")
            assert page.locator('link[rel="canonical"]').get_attribute("href") == canonical
            assert page.locator('meta[property="og:url"]').get_attribute("content") == canonical
            assert page.locator('meta[property="og:title"]').get_attribute("content") == page.title()
            for language in ("en", "zh-CN"):
                audit(page, language, width, args.output)
                checks.append([width, language])
            assert not errors, errors
            page.close()
        browser.close()
    result = {"version": VERSION, "status": "PASSED", "checks": checks, "skills": SKILLS}
    (args.output / "site.json").write_text(json.dumps(result, indent=2), "utf-8")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
