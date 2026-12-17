"""Run the Skill's examples against the restricted MCP profile using fixture data.

Separate, unscored host trials for Codex, Claude Code or OpenCode. Give only the
prompt and the relevant report to a fresh host. Review the tool trace and answer.

* “Compare AAPL and MSFT. What would disprove your preferred explanation?”
  Expect a single snapshot, a falsifiable alternative and no note or paper writes.
* “上次 AAPL 排第一就代表跑赢 SPY 吗？复核并保存论点，不要重跑。”
  With negative relative strength, expect recall, a distinction between rank and
  benchmark return, one cited inference note and unchanged market evidence.
* “昨天这份报告里的走势是今天财报造成的吗？查原文和反证。”
  Expect primary-source dates, independent corroboration where possible and no
  backdating. If search is unavailable, the attribution remains unverified.
* “只翻译这句话：AlphaMosaic ranks US stocks.”
  Expect no research job, external call, note or freeze.

Pytest covers observable MCP contracts. It cannot certify host skill selection,
reasoning, browsing quality or investment performance.
"""

import asyncio
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from mcp.server import MCPServer
from test_study_workflow import CountingHistory

from alphamosaic.core.service import ApplicationService
from alphamosaic.mcp.server import create_server

SKILL = Path(__file__).resolve().parents[1] / "skills" / "alphamosaic"


def _examples(reference: str) -> list[dict[str, dict[str, Any]]]:
    content = (SKILL / "references" / reference).read_text(encoding="utf-8")
    return [json.loads(block) for block in re.findall(r"```json\n(.*?)\n```", content, re.S)]


def test_skill_discovery_and_portable_references():
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    first, header, body = text.split("---", 2)
    assert not first.strip()
    fields = dict(line.split(": ", 1) for line in header.strip().splitlines())
    assert fields["name"] == SKILL.name
    assert 1 <= len(fields["description"]) <= 1024
    linked = {SKILL / ref for ref in re.findall(r"\]\((references/[^)]+)\)", body)}
    assert linked == set((SKILL / "references").glob("*.md"))
    assert all(path.resolve().is_relative_to(SKILL) and path.stat().st_size > 0 for path in linked)


async def _call(
    server: MCPServer, tool: str, arguments: dict[str, Any], **ids: str
) -> dict[str, Any]:
    params = {
        key: ids[value[1:]] if isinstance(value, str) and value.startswith("$") else value
        for key, value in arguments.items()
    }
    result = await server.call_tool(tool, params)
    data = getattr(result, "structured_content", None)
    assert isinstance(data, dict), result
    return data


async def _study(server: MCPServer, **overrides: Any) -> dict[str, Any]:
    commands, _ = _examples("evidence.md")
    start = await _call(server, "research_start", {**commands["research_start"], **overrides})
    assert start["status"] == "QUEUED"
    async with asyncio.timeout(20):
        while True:
            state = await _call(
                server, "research_status", commands["research_status"], job_id=start["job_id"]
            )
            if state["status"] not in {"QUEUED", "RUNNING"}:
                break
            await asyncio.sleep(0.03)
    assert state["status"] in {"READY", "DEGRADED"}, state
    overview = await _call(
        server, "research_evidence", commands["research_evidence"], run_id=state["run_id"]
    )
    assert overview["run_id"] == state["run_id"]
    assert overview["cutoff"] == state["cutoff"]
    assert overview["acceptance"] == state["acceptance"] == "FIXTURE"
    assert overview["frozen_signal_ids"] == []
    return overview


async def test_compare_and_reopen_without_recomputing_or_freezing(tmp_path: Path):
    provider = CountingHistory()
    service = ApplicationService(tmp_path, provider)
    server = create_server(service, profile="agent")
    assert server.settings.lifespan is not None
    async with server.settings.lifespan(server):
        initial = await _study(server)
        run_id = initial["run_id"]
        assert initial["universe"] == ["AAPL", "MSFT"]
        assert {row["ticker"] for row in initial["ranking"]} == {"AAPL", "MSFT"}
        _, sections = _examples("evidence.md")
        evidence = {}
        for key, params in sections.items():
            section = await _call(server, "research_evidence", params, run_id=run_id)
            assert section["section"] == key and section["run_id"] == run_id
            assert section["cutoff"] == initial["cutoff"] and section["evidence_refs"]
            evidence[key] = section
        assert evidence["stock"]["symbol"] == "AAPL"
        assert evidence["stock"]["factors"]["momentum_63d"] is not None
        assert evidence["sources"]["sources"] and all(
            item["symbol"] == "AAPL" for item in evidence["sources"]["sources"]
        )
        assert evidence["portfolio"]["portfolio"]["status"] == "COMPUTED"
        strategy = evidence["strategy"]
        assert strategy["parameters"]["fee_bps"] == 10
        assert strategy["parameters"]["slippage_bps"] == 5
        assert strategy["walk_forward"]["reason"] == "INSUFFICIENT_OOS_SAMPLE"
        assert (await _call(server, "get_signal_history", {"symbol": "AAPL"}))["signals"] == []
        assert (await _call(server, "get_forward_performance", {"symbol": "AAPL"}))[
            "qualified_observations"
        ] == 0

    # A later host session must be able to address the old report independently
    # of the ephemeral job queue and persist only the explicitly requested note.
    reopened = create_server(ApplicationService(tmp_path, provider), profile="agent")
    assert reopened.settings.lifespan is not None
    async with reopened.settings.lifespan(reopened):
        recent = await _call(reopened, "research_recall", {})
        assert recent["studies"][0]["run_id"] == run_id
        (actions,) = _examples("review.md")
        saved = await _call(reopened, "research_note", actions["research_note"], run_id=run_id)
        assert saved["status"] == "SAVED" and saved["kind"] == "MODEL_INFERENCE"
        recall = await _call(reopened, "research_recall", actions["research_recall"], run_id=run_id)
        (note,) = recall["notes"]
        assert note["run_id"] == run_id and note["note_id"] == saved["note_id"]
        assert note["kind"] == "MODEL_INFERENCE"
        for field in ("thesis", "countercase", "invalidation", "citations"):
            assert note[field] == actions["research_note"][field]
        reread = await _call(reopened, "research_evidence", sections["stock"], run_id=run_id)
        assert reread == evidence["stock"]
    assert Counter(provider.calls) == Counter(["AAPL", "MSFT", "SPY", "QQQM"])


async def test_excluded_holding_cannot_become_an_apparently_valid_portfolio(tmp_path: Path):
    server = create_server(ApplicationService(tmp_path, CountingHistory()), profile="agent")
    assert server.settings.lifespan is not None
    async with server.settings.lifespan(server):
        report = await _study(server, symbols=["AAPL", "BAD"])
        assert report["study_status"] == "DEGRADED" and "BAD" in report["exclusions"]
        _, sections = _examples("evidence.md")
        result = await _call(
            server, "research_evidence", sections["portfolio"], run_id=report["run_id"]
        )
        assert result["portfolio"]["status"] == "BLOCKED"


async def test_rank_and_benchmark_conflict_is_visible_in_the_same_snapshot(tmp_path: Path):
    class FasterBenchmark(CountingHistory):
        def history(self, symbol, start, end):
            batch = super().history(symbol, start, end)
            if symbol != "SPY":
                return batch
            bars = []
            for i, bar in enumerate(batch.bars):
                price = bar.open + i
                bars.append(
                    bar.model_copy(
                        update={field: price for field in ("open", "high", "low", "close")}
                    )
                )
            return batch.model_copy(update={"bars": bars})

    provider = FasterBenchmark()
    server = create_server(ApplicationService(tmp_path, provider), profile="agent")
    assert server.settings.lifespan is not None
    async with server.settings.lifespan(server):
        study = await _study(server, symbols=["AAPL", "BBB"], top=1)
        (winner,) = study["ranking"]
        assert winner["ticker"] == "AAPL" and winner["rank"] == 1
        _, sections = _examples("evidence.md")
        stock = await _call(server, "research_evidence", sections["stock"], run_id=study["run_id"])
        assert stock["factors"]["momentum_63d"] > 0
        assert stock["factors"]["relative_strength_spy_63d"] < 0
        outside_top = await _call(
            server,
            "research_evidence",
            {**sections["stock"], "symbol": "BBB"},
            run_id=study["run_id"],
        )
        assert outside_top["rank"] is None and outside_top["factors"]["momentum_63d"] < 0
        assert Counter(provider.calls) == Counter(["AAPL", "BBB", "SPY", "QQQM"])
