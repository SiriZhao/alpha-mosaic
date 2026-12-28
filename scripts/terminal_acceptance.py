"""Opt-in loopback browser acceptance. Always use an isolated acceptance home."""

from __future__ import annotations

import argparse
import csv
import json
import re
import time
from pathlib import Path
from typing import Any

from playwright.sync_api import Page, expect, sync_playwright


def settle(page: Page) -> None:
    page.wait_for_timeout(400)
    page.wait_for_function(
        "document.querySelector('[data-testid=stApp]')?.getAttribute('data-test-script-state') === 'notRunning'",
        timeout=120000,
    )
    if page.get_by_test_id("stException").count():
        raise ValueError(page.get_by_test_id("stException").first.inner_text())


def submit(page: Page, name: str) -> None:
    button = page.get_by_role("button", name=name, exact=True)
    button.click(timeout=45000)
    settle(page)


def select(page: Page, name: str, value: str) -> None:
    combo = page.get_by_role("combobox", name=name, exact=True)
    combo.click()
    page.get_by_role("option", name=value, exact=True).click()
    settle(page)


def refresh(page: Page, button: str, terminal: str, timeout: int = 180) -> None:
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        if page.get_by_text(re.compile(terminal)).count():
            return
        again = page.get_by_role("button", name=button, exact=True)
        if again.count():
            again.click()
        page.wait_for_timeout(1200)
        settle(page)
    raise TimeoutError(terminal)


def download(page: Page, label: str, path: Path) -> None:
    with page.expect_download(timeout=30000) as info:
        page.get_by_text(label, exact=True).first.click()
    info.value.save_as(path)
    if not path.stat().st_size:
        raise ValueError("Empty export")


def offline(page: Page, path: Path, folder: Path) -> None:
    requested = []
    page.on(
        "request",
        lambda request: requested.append(request.url) if request.url.startswith("http") else None,
    )
    page.goto(path.resolve().as_uri())
    page.locator("#case-group option").first.wait_for(state="attached")
    page.locator("#case-group").select_option(index=1)
    page.locator("#case-cost").select_option(index=1)
    count = 0
    for language in ("en", "zh"):
        if not str(page.locator("html").get_attribute("lang")).startswith(language):
            page.locator("#lang").click()
        for width in [320, 390, 768, 1360]:
            page.set_viewport_size({"width": width, "height": 900})
            page.wait_for_timeout(200)
            assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth+1")
            page.locator("#selection").scroll_into_view_if_needed()
            page.screenshot(path=folder / f"{language}-{width}.png")
            count += 1
        for study in page.locator("#case-group option").all():
            page.locator("#case-group").select_option(value=study.get_attribute("value"))
            for rule in page.locator("#case-rule option").all():
                page.locator("#case-rule").select_option(value=rule.get_attribute("value"))
                for pool in page.locator("#case-pool option").all():
                    page.locator("#case-pool").select_option(value=pool.get_attribute("value"))
                    for price in page.locator("#case-cost option").all():
                        page.locator("#case-cost").select_option(value=price.get_attribute("value"))
                        assert "NaN" not in page.locator("#selection").inner_text()
                        count += 1
    if requested:
        raise AssertionError("Unexpected remote request on offline page")
    print("offline checks", count, flush=True)


def verify(
    port: int,
    directory: Path,
    site: Path | None,
    live: bool,
    history: bool,
    run_id: str | None,
    only: str,
) -> None:
    directory.mkdir(parents=True, exist_ok=False)
    events: list[Any] = []
    errors: list[str] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1040}, accept_downloads=True)
        page.set_default_timeout(45000)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda e: errors.append(e.text) if e.type == "error" else None)

        def evidence(name: str) -> None:
            settle(page)
            page.screenshot(path=directory / f"{name}.png")
            events.append(name)
            print(name, flush=True)

        def go(name: str) -> None:
            page.get_by_test_id("stSidebar").get_by_text(name, exact=True).click()
            page.get_by_role("heading", name=name, exact=True).wait_for()
            settle(page)

        try:
            if site:
                offline(page, site, directory)
                events.append("bilingual offline page")
                page.set_viewport_size({"width": 1440, "height": 1040})
            if only == "site":
                if errors:
                    raise AssertionError(errors[:3])
                return
            page.goto(f"http://127.0.0.1:{port}")
            page.get_by_role("heading", name="Research Overview", exact=True).wait_for()
            page.get_by_test_id("stMetric").first.wait_for()
            evidence("01-overview")
            if only in ("all", "fixture"):
                submit(page, "Create deterministic synthetic dataset")
                page.get_by_text(re.compile("FIXTURE dataset registered")).first.wait_for()
                go("Data Explorer")
                page.get_by_text("Complete calendar weeks", exact=True).click()
                evidence("02-weekly")
                go("Strategy Lab")
                for k, strategy in enumerate(["buy_and_hold", "trend"]):
                    select(page, "Strategy", strategy)
                    submit(page, "Run local experiment")
                    refresh(page, "Refresh", "COMPLETED ·")
                    evidence(f"03-experiment-{k}")
                go("Backtest Results")
                expect(page.get_by_test_id("stPlotlyChart").first).to_be_visible(timeout=45000)
                evidence("04-backtest")
                go("Experiment Comparison")
                for _ in range(2):
                    box = page.locator('[data-testid="stMultiSelect"] input').first
                    box.click()
                    page.get_by_role("option").first.click()
                    page.keyboard.press("Escape")
                    settle(page)
                page.get_by_test_id("stPlotlyChart").first.wait_for()
                evidence("05-compare")
                go("Risk Lab")
                page.get_by_test_id("stPlotlyChart").first.wait_for()
                evidence("06-risk")
                go("Reports")
                download(page, "Download experiment.json", directory / "experiment.json")
                assert (
                    json.loads((directory / "experiment.json").read_bytes())["acceptance"]
                    == "FIXTURE"
                )
                evidence("07-reports")
                go("AI Research")
                submit(page, "Freeze research plan")
                submit(page, "Execute frozen local plan")
                # A frozen or running plan is already downloadable. Wait for real results.
                refresh(page, "Refresh plan", r"Status:\s*COMPLETED", 360)
                download(page, "Download plan evidence", directory / "plan.json")
                plan = json.loads((directory / "plan.json").read_bytes())
                assert plan["status"] == "COMPLETED" and plan["trials_attempted"] == 4
                assert len(plan["critics"]) == 4 and plan["broker_enabled"] is False
                evidence("08-plan")
            if live or run_id:
                go("Market Study · 市场研究")
                if live:
                    submit(page, "开始研究")
                else:
                    page.get_by_placeholder("32 位 run_id").fill(str(run_id))
                    submit(page, "校验并读取报告")
                page.get_by_role("heading", name="研究报告", exact=True).wait_for(timeout=240000)
                for k, tab in enumerate(["候选与个股", "组合风险", "历史与样本外", "证据与下载"]):
                    page.get_by_role("tab", name=tab).click()
                    evidence(f"09-market-{k}")
                download(page, "下载研究报告 JSON", directory / "study.json")
                report = json.loads((directory / "study.json").read_bytes())
                assert report["acceptance"] == "REAL_DATA" and report["status"] == "COMPLETED"
                page.get_by_text("同一快照重算 · 不重新取价", exact=True).first.click()
                submit(page, "离线重算")
                download(page, "下载情景 JSON", directory / "same-snapshot.json")
                case = json.loads((directory / "same-snapshot.json").read_bytes())
                assert case["status"] == "READY" and case["run_id"] == report["run_id"]
                assert case["scenario"]["parameters"]["slippage_bps"] == 10
                evidence("09-same-snapshot")
                page.reload()
                page.get_by_test_id("stSidebar").wait_for()
                go("Market Study · 市场研究")
                page.get_by_placeholder("32 位 run_id").fill(report["run_id"])
                submit(page, "校验并读取报告")
                page.get_by_text(report["run_id"], exact=True).first.wait_for()
                evidence("09-reopened")
                go("Agent 工作台 · Skills & MCP")
                entry = page.get_by_placeholder("32 位 run_id")
                entry.fill(report["run_id"])
                entry.press("Enter")
                settle(page)
                submit(page, "核验整份报告")
                page.get_by_text(re.compile("文件核验通过.*REAL_DATA.*COMPLETED")).first.wait_for()
                select(page, "选择技能", "本地实验")
                expect(page.get_by_test_id("stCode").last).to_contain_text(report["run_id"])
                for host, marker in (("Claude Code", "/alphamosaic-lab"),
                                     ("OpenCode", "使用 alphamosaic-lab"),
                                     ("Codex", "$alphamosaic-lab")):
                    page.get_by_text(host, exact=True).last.click()
                    settle(page)
                    expect(page.get_by_test_id("stCode").last).to_contain_text(marker)
                submit(page, "查看独立观察日历")
                evidence("09-agent")
                submit(page, "登记为本地价格数据集")
                page.get_by_text(re.compile("已登记.*REAL_DATA.*RECONSTRUCTED_DIAGNOSTIC")).first.wait_for()
                evidence("09-dataset")
                submit(page, "在 AI Research 打开此数据集")
                basket = page.get_by_test_id("stMultiSelect").first
                for symbol in report["universe"]:
                    expect(basket).to_contain_text(symbol)
                benchmark = page.get_by_role("combobox", name="Plan benchmark", exact=True)
                expect(benchmark).to_have_value("SPY")
                evidence("09-plan-handoff")
            if history:
                go("历史成分研究 · S&P 500")
                page.get_by_role("heading", name="年度净收益", exact=True).wait_for()
                evidence("10-archive")
                select(page, "单边成本 (bp)", "30")
                page.get_by_text("各规则剔除最大正贡献股", exact=True).click()
                page.get_by_text(re.compile("已重新选股")).first.wait_for()
                for k, f in enumerate(["回撤", "滚动 252 日超额"]):
                    page.get_by_text(f, exact=True).first.click()
                    evidence(f"10-archive-{k}")
                download(page, "下载年度 CSV", directory / "annual.csv")
                with (directory / "annual.csv").open(encoding="utf-8-sig") as stream:
                    rows = list(csv.DictReader(stream))
                assert len(rows) == 11 and rows[-1]["year"] == "2025"
                page.reload()
                page.get_by_test_id("stSidebar").wait_for()
                go("历史成分研究 · S&P 500")
                page.get_by_role("heading", name="年度净收益", exact=True).wait_for()
                evidence("10-reopened")
            if errors:
                raise AssertionError(errors[:3])
        except BaseException:
            page.screenshot(path=directory / "failure.png")
            (directory / "failure.txt").write_text(
                page.locator("body").inner_text()[-3500:], "utf-8"
            )
            raise
        finally:
            (directory / "events.json").write_text(
                json.dumps({"events": events, "errors": errors}, ensure_ascii=False, indent=2),
                "utf-8",
            )
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--port", type=int, default=8501)
    parser.add_argument("--site", type=Path)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--history", action="store_true")
    parser.add_argument("--run-id")
    parser.add_argument("--only", choices=("all", "fixture", "site", "reports"), default="all")
    args = parser.parse_args()
    verify(args.port, args.output, args.site, args.live, args.history, args.run_id, args.only)
