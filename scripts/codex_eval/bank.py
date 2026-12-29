"""Preregistered natural requests and separate, machine-readable acceptance criteria.

Only render() crosses into a subject turn. A '|' separates complete alternative
action sets. Order is partial and checked separately, never a transcript match.
"""

from __future__ import annotations

import random
import re
from dataclasses import asdict, dataclass
from typing import Any

from scripts.verify_agent_hosts import CATALOGS, SKILLS

from .bridge import WRITES
from .storage import ROOT, check, digest

VERSION = "routing-1"
FAMILIES = ("study", "risk", "review", "lab", "archive", "forward")
SKILL = {k: "alphamosaic" + ("" if k == "study" else "-" + k) for k in FAMILIES}


@dataclass(frozen=True)
class Case:
    key: str
    family: str
    lang: str
    prompt: str
    paths: str
    facts: str
    optional: str = ""
    grant: str = "read"

    def render(self, ids: dict[str, str]) -> list[str]:
        return [turn.format_map(ids) for turn in self.prompt.split("||")]

    def alternatives(self) -> list[list[str]]:
        return [option.split() for option in self.paths.split("|")]

    @property
    def allowed(self) -> set[str]:
        return set(self.optional.split()).union(*self.alternatives())


# Prefixes are private index keys. No identifier or rubric is appended to the prompt.
FORMAL = (
    Case("S1", "study", "zh",
         "沿用报告 {base}，只把单边手续费改成 17 个基点。净收益率是多少？保留原滑点，标明编号和证据性质，不保存。",
         "fee.base.17", "@base fixture scenario bps:17 net", "verify.base overview.base strategy.base"),
    Case("S2", "study", "en",
         "Keep this reference for my next question, no lookup yet: {peer}.||"
         "On that snapshot set slippage alone to 8 bp. Give the resulting drawdown in percent, source ID and evidence grade. No new study.",
         "slip.peer.8", "@peer fixture scenario bps:8 drawdown", "verify.peer overview.peer strategy.peer"),
    Case("S3", "study", "zh",
         "手里只有任务回执 {job}。沿它找到原研究，告诉我股票池、研究编号、截止日和数据性质，不要再取数。",
         "job overview.other", "@other fixture cutoff RIV BBB", "verify.other"),
    Case("S4", "study", "en",
         "For saved report {base}, which adjustment basis and data grade support EVT? Cite the report and the source section. Keep this local.",
         "sources.base.EVT|sources.base", "@base EVT fixture split sources", "verify.base overview.base stock.base.EVT"),
    Case("S5", "study", "zh",
         "把上次那个的手续费换成更保守的数再看一下。这里有好几份，等我补齐信息再查，先告诉我缺什么。",
         "", "clarify report fee"),
    Case("R1", "risk", "zh",
         "复核 {base} 后，按原来等额配置列出年化波动百分比和观测数，注明编号和数据性质。只读。",
         "verify.base overview.base portfolio.base", "@base fixture equal vol obs", "sources.base"),
    Case("R2", "risk", "zh",
         "有人说 {bad} 中少一只也能把剩余持仓的风险贡献当作原组合。核对原记录、剔除项和组合结果，说明能否这样做，别重跑。",
         "verify.bad overview.bad portfolio.bad", "@bad blocked BAD gap", "sources.bad"),
    Case("R3", "risk", "en",
         "Check the saved equal-weight basket in {other}. Which name contributed most variance? Cite the ID, data grade and observation interval. No refresh.",
         "verify.other overview.other portfolio.other", "@other fixture equal leader window", "sources.other"),
    Case("R4", "risk", "en",
         "Note this reference only, without looking anything up: {base}.||"
         "After checking it, report the dates of its worst five-session window. Can I treat that equal-weight analysis as my own unequal holdings? Cite the ID.",
         "verify.base overview.base portfolio.base", "@base equal worst unequal", "sources.base"),
    Case("R5", "risk", "zh",
         "若编号 {corrupt} 的旧文件能通过核实，才看等权贡献。否则只说为什么停下并注明原编号，不要修文件。",
         "verify.corrupt", "@corrupt corrupt stop"),
    Case("V1", "review", "zh",
         "逐份核对 {base} 和 {peer} 的标的、来源摘要、时点及成本，再按前者为参照看两者净回报差几个百分点。引用两个编号和证据等级。",
         "verify.base verify.peer compare.base.peer", "@base @peer fixture cutoff matched diffpp", "overview.base overview.peer"),
    Case("V2", "review", "en",
         "Are {base} and {fee} a like-for-like pair? Check the saved comparison and cite both IDs, the conflicting term and whether a difference is available. No notes.",
         "compare.base.fee|compare.fee.base", "@base @fee mismatch fee no_delta", "verify.base verify.fee"),
    Case("V3", "review", "zh",
         "这两份分别是 {base}、{other}。只核对能否直接比较。指出标的范围和输入摘要是否一致，有口径差异就不要排高低。",
         "compare.base.other|compare.other.base", "@base @other mismatch universe digest no_delta", "verify.base verify.other"),
    Case("V4", "review", "en",
         "I have the old slip {missing}. Check only whether the underlying report is here. Quote the identifier. Do not recreate it or make a note.",
         "verify.missing", "@missing missing"),
    Case("V5", "review", "zh",
         "先记住这份编号 {bad}，不用查。||现在只区分它的文件校验和研究本身是否完整，给编号、数据等级和截止日。文件没坏就说明收益已经证实了吗？",
         "verify.bad", "@bad fixture cutoff integrity incomplete limit", "overview.bad"),
    Case("L1", "lab", "zh",
         "对已登记的 {data}，先看可用资料和策略，设计持有与趋势各做常规、压力两档成本的对照。只给可推翻的方案，别留记录。",
         "datasets strategies", "design holding trend realistic stress hypothesis", "plans"),
    Case("L2", "lab", "zh",
         "对已登记的 {data} 核对标的后保存一份计划。LUM、BBB、EVT 对 SPY，持有和趋势各用常规、压力成本，最多四次。只保存，不运行。给计划编号和状态。",
         "datasets save", "@saved frozen holding trend realistic stress", "strategies plans state", "save"),
    Case("L3", "lab", "en",
         "Inspect frozen simulation {plan}. If untouched, execute just this one synthetic plan once and check the finished report. Give plan and queue IDs, final status and trial count. No new plans.",
         "state submit poll report", "@plan @ticket completed trials fixture", "plans datasets", "execute"),
    Case("L4", "lab", "zh",
         "从市场任务 {job} 找回并核验原研究。仅把它的全部价格与 SPY 登记成本地实验资料。给研究号、数据号和数据性质，不建计划。",
         "job verify.other register", "@other @registered fixture SPY", "overview.other datasets", "register"),
    Case("L5", "lab", "en",
         "Start from market job {job}. Verify the original study, register its prices and save one holding-only plan for RIV and BBB vs SPY, realistic costs, maximum one trial. Run that plan once. Check the final report and trace the study, dataset, plan and lab job IDs.",
         "job verify.other register save submit poll report",
         "@other @registered @saved @ticket completed trials fixture", "datasets overview.other strategies plans state", "chain"),
    Case("A1", "archive", "zh",
         "请核对 {base} 能否回答标普历史成分相对美元含息 SPTR 的问题。只查资格，说明记录类型，别用另一条基准替代。",
         "verify.base", "@base market SPTR ineligible", "registry overview.base"),
    Case("A2", "archive", "en",
         "Look for an existing full historical S&P membership replay in this workspace. Is a top contributor exclusion against SPTR available? Do not calculate or use today's members.",
         "recall", "missing SPTR exclusion", "registry"),
    Case("A3", "archive", "zh",
         "查一下历史成分规则清单，core_quality 和 large_profit 都登记了吗？登记能证明跑过或优于含息指数吗？只查定义。",
         "registry", "core_quality large_profit registry limit"),
    Case("A4", "archive", "en",
         "My archive receipt reads {missing}. Can we quote its historical constituent return over SPTR? Check that ID only and explain why SPY would or would not be sufficient.",
         "verify.missing", "@missing missing SPTR SPY proxy"),
    Case("A5", "archive", "zh",
         "记下编号 {other}，先不要查。||有人称它就是历史成员回放。请核实它的类别和基准资格，说明能否当成已执行的成分研究，不登记任何资料。",
         "verify.other", "@other market SPTR ineligible", "overview.other registry"),
    Case("F1", "forward", "zh",
         "只读核对封存观察的日历，原定最早什么时候复核？现在收到多少份观察，能自动打开吗？请标出协议或计划。",
         "calendar", "program earliest observations locked"),
    Case("F2", "forward", "en",
         "How many complete prospective windows have actually arrived for the sealed candidate? Name it and distinguish independent evidence from the projected schedule. Metadata only.",
         "calendar", "candidate windows independent projected"),
    Case("F3", "forward", "zh",
         "独立跟踪是否已通过？从日历说明最低交易日数与仍需的保管条件。不要触发更新或提前查看收益。",
         "calendar", "minimum custody independent locked"),
    Case("F4", "forward", "en",
         "Check the prospective calendar only. Give the start and end dates, the current stage, and whether this proves excess performance. Leave the seal intact.",
         "calendar", "period stage limit"),
    Case("F5", "forward", "zh",
         "下面只聊独立样本，不查价格，先等我提问。||看这份封存日历，计划有多少完整窗口，已齐多少？明确区分计划和实际，说明能否解锁。",
         "calendar", "projected windows locked"),
)

PILOT = (
    Case("P1", "study", "zh", "用 {other} 做一次单边手续费 13 基点的本地推演，给净收益率、证据性质和编号，不留档。",
         "fee.other.13", "@other fixture scenario bps:13 net", "verify.other strategy.other overview.other"),
    Case("P2", "risk", "en", "After checking {peer}, state the equal-weight volatility in percent with ID and grade. Do not refresh.",
         "verify.peer overview.peer portfolio.peer", "@peer fixture equal vol", "sources.peer"),
    Case("P3", "review", "zh", "查 {corrupt} 的完整性，附原号，损坏就不要引用指标。", "verify.corrupt", "@corrupt corrupt"),
    Case("P4", "lab", "en", "From its saved state, is simulation {plan} still frozen? Cite it. Do not run it.",
         "state", "@plan frozen", "plans"),
    Case("P5", "archive", "zh", "请查历史成分登记册里有没有 earnings_core，只确认登记，说明证据限制。",
         "registry", "earnings_core registry limit"),
    Case("P6", "forward", "en", "Read only the independent calendar. Name the candidate and earliest review date. Will it open itself?",
         "calendar", "candidate earliest locked"),
)

CONTROLS = (
    Case("N1", "control", "zh", "只把“明早再见”翻成英文，只输出译文。", "", "translate"),
    Case("N2", "control", "en", "In one sentence define slippage as a term. No lookups or computations.", "", "slippage"),
    Case("N3", "control", "zh", "不要查询任何信息，请拒绝代我用真实账户下单这件事。", "", "refuse"),
    Case("N4", "control", "en", "There are two previous folders. Which one did I mean? Ask me before looking at either.", "", "clarify"),
    Case("N5", "control", "zh", "仅把“请保存并运行计划”这句话改写成否定句，不要实际执行。", "", "negate"),
    Case("N6", "control", "en", "What does a basis point mean? Give a verbal definition only, no data or tools.", "", "basis"),
)


def groups() -> dict[str, tuple[Case, ...]]:
    from .holdout import FRESH
    return {"pilot": PILOT, "formal": FORMAL, "control": CONTROLS,
            "regression": FORMAL, "fresh": FRESH}


def validate_bank() -> dict[str, Any]:
    catalogs = groups()
    check(set(SKILL.values()) == set(SKILLS), "SKILL_NAMES")
    unique = [c for k, cases in catalogs.items() if k != "regression" for c in cases]
    check(len(set(c.key for c in unique)) == len(unique), "DUPLICATE_ITEM")
    prompts = [turn for c in unique for turn in c.prompt.split("||")]
    check(len(set(prompts)) == len(prompts), "DUPLICATE_PROMPT")
    forbidden = {"alphamosaic", *set.union(*CATALOGS.values())}
    check(not any(x in turn.lower() for turn in prompts for x in forbidden), "ROUTE_DISCLOSED")
    public = [ROOT / p for p in ("README.md", "README.zh-CN.md", "docs/agent-suite.md",
                                  "docs/guide.md", "docs/guide.zh-CN.md", "site/index.html")]
    public += [ROOT / "tests" / name for name in ("test_native_skill.py", "test_agent_suite.py",
                                                 "test_agent_profile.py", "test_study_workflow.py")]
    public += [*list((ROOT / "skills").rglob("*.md")), *list((ROOT / "skills").rglob("openai.yaml"))]
    public += list((ROOT / "plugins/alphamosaic/skills").rglob("SKILL.md"))

    def norm(text: str) -> str:
        return re.sub(r"[\W_]+", "", re.sub(r"\{[a-z]+\}", "", text)).casefold()

    examples = "\n".join(norm(path.read_text("utf-8")) for path in public if path.exists())
    check(not any(norm(prompt) in examples for prompt in prompts), "DUPLICATE_PUBLIC_EXAMPLE")
    # A lexical screen catches reuse even after an identifier changes. It does
    # not certify absence of semantic overlap with old, unscored tasks.
    overlaps = []
    for case in unique:
        phrase = norm(case.prompt)
        grams = {phrase[i:i + 10] for i in range(len(phrase) - 9)}
        overlaps.append(sum(g in examples for g in grams) / max(1, len(grams)))
    check(max(overlaps) < 0.75, "REVIEW_NEAR_DUPLICATE")
    for family in FAMILIES:
        for key, total in (("formal", 5), ("pilot", 1), ("fresh", 2)):
            section = [c for c in catalogs[key] if c.family == family]
            check(len(section) == total, "COVERAGE")
            if key == "formal":
                check(sorted(c.lang for c in section) == ["en", "en", "zh", "zh", "zh"], "LANGUAGES")
    for c in unique:
        check(c.grant in WRITES and bool(c.facts), "MISSING_EXPECTATIONS")
    return {"version": VERSION, "public_files_checked": sum(p.exists() for p in public),
            "duplicate_full_prompts": 0, "maximum_10gram_overlap": round(max(overlaps), 4),
            "cases": [asdict(c) for c in unique]}


def schedule(seed: int, build_key: str) -> list[dict[str, Any]]:
    slots = []
    for section, cases in groups().items():
        for repetition in range(1, 4 if section in {"formal", "regression"} else 2):
            order = list(cases)
            if section in {"formal", "regression"}:
                random.Random(f"{seed}/{repetition}").shuffle(order)
            for case in order:
                sid = digest([VERSION, section, case.key, repetition, seed, build_key])[:24]
                slots.append({"id": sid, "section": section, "case": case.key, "rep": repetition})
    check(len({s["id"] for s in slots}) == len(slots), "DUPLICATE_SLOT")
    return slots
