"""Local, explicit Agent handoffs. Rendering never calls a model or starts research."""

import re
from typing import Any

import streamlit as st

from alphamosaic.core.service import ApplicationService

PAGE = "Agent 工作台 · Skills & MCP"
TASKS = {
    "比较与筛选": ("alphamosaic", "比较 AAPL、MSFT 和 JPM，找出最能推翻排名的证据。不要冻结信号。"),
    "组合风险": ("alphamosaic-risk", "用已有研究解释等权组合的方差贡献和最差五日表现。"),
    "报告核验": ("alphamosaic-review", "核对已有报告的证据、截止时间和限制。不要更新行情或保存笔记。"),
    "本地实验": ("alphamosaic-lab", "根据已有研究拟定持有与趋势的成本对照。只拟案，不登记数据或执行。"),
    "历史成分": ("alphamosaic-archive", "核验已有历史成分研究。与 SPTR 对照，检查成本翻倍和最大贡献股影响。"),
    "前向观察": ("alphamosaic-forward", "读取独立观察日历。列出缺口和最早核验时间，保持收益封存。"),
}
SERVERS = [
    ("alphamosaic", 10, "市场研究、复算、笔记与纸面观察"),
    ("alphamosaic-evidence", 4, "核验文件、比较口径和读取日历"),
    ("alphamosaic-lab", 14, "登记价格快照、冻结计划和实验"),
]


def plan_defaults(manifest: dict[str, Any], receipt: dict[str, Any]) -> tuple[list[str], int]:
    instruments: list[str] = manifest["instruments"]
    metadata = manifest.get("metadata")
    if isinstance(metadata, dict) and metadata.get("scope") == "STUDY_PRICES_AND_SPY_ONLY":
        symbols = receipt.get("symbols")
        if (receipt.get("status") == "READY" and receipt.get("dataset_id") == manifest["dataset_id"]
                and isinstance(symbols, list) and symbols and all(isinstance(s, str) for s in symbols)
                and len(set(symbols)) == len(symbols) and set(symbols) | {"SPY"} == set(instruments)):
            return symbols, instruments.index("SPY")
        # Prices cannot tell us whether SPY was also part of the original universe.
        return [], instruments.index("SPY") if "SPY" in instruments else 0
    return [instruments[0]], 0


def _open_plan(dataset_id: str) -> None:
    st.session_state.workspace = "AI Research"
    st.session_state.plan_selection = dataset_id


def _use(run_id: str) -> None:
    st.session_state.agent_run = run_id
    st.session_state.pop("agent_receipt", None)
    st.session_state.pop("agent_dataset", None)


def _check(service: ApplicationService, run_id: str) -> dict[str, Any] | None:
    if st.button("核验整份报告", disabled=not run_id, type="primary"):
        with st.spinner("核对报告与试验文件，历史档案可能需要数秒"):
            st.session_state.agent_receipt = service.verify_study(run_id)
            st.session_state.pop("agent_dataset", None)
    receipt = st.session_state.get("agent_receipt")
    if not receipt or receipt.get("run_id") != run_id:
        return None
    if receipt["status"] != "READY":
        st.warning("核验未通过 · " + receipt["status"] + " · " + " / ".join(receipt.get("diagnostics", [])))
        return None
    st.success(f"文件核验通过 · {receipt['kind']} · {receipt['acceptance']} · {receipt['study_status']}")
    st.caption(f"截止 {receipt['cutoff']}。完整性核验只检查本地证据，无法认证行情来源或超额收益。")
    st.json(receipt, expanded=False)
    return receipt


def screen(service: ApplicationService) -> None:
    st.subheader("在你的 Agent 中继续研究")
    st.caption("以下为完整接入包提供的能力。实际连接状态以宿主的技能列表和 MCP 工具清单为准。")
    for col, (name, count, description) in zip(st.columns(3), SERVERS, strict=True):
        col.metric(name, f"{count} 个工具")
        col.caption(description)
    with st.expander("如何连接同一项目"):
        st.write("在 Windows 启动包目录连接默认项目。自定义项目请给 connect 和 terminal 传相同的 --project。")
        st.code(r".\AlphaMosaic.cmd connect --host all", language="powershell")
        st.write("检查项目配置后打开新的宿主会话。精简模式只包含 alphamosaic 和 10 个研究工具。")
        st.link_button("查看安装与回退说明", "https://github.com/SiriZhao/alpha-mosaic/blob/main/docs/agent-suite.md")
    st.divider()
    left, right = st.columns([1, 1], gap="large")
    with left:
        st.subheader("1　核对本地研究")
        history = service.research_recall()
        with st.expander("从近期记录选择"):
            records = [
                (r["run_id"], f"{r['cutoff'][:10]} · {', '.join(r['universe'])} · {r['acceptance']}")
                for r in history.get("studies", [])
            ] + [
                (r["run_id"], "历史成分 · " + ("完整" if r.get("full") else "快速"))
                for r in history.get("archive_runs", []) if r["status"] == "READY"
            ]
            for i, (key, title) in enumerate(records):
                st.button(f"{title} · {key[:8]}", key=f"agent_recent_{i}", on_click=_use, args=(key,))
            if not records:
                st.caption("没有可选的已完成报告。可先在市场研究页面创建一份研究。")
            if history.get("unverified_run_ids") or history.get("status") != "READY":
                st.warning("存在无法读取的记录，请检查原始研究目录。")
        run_id = st.text_input("研究编号", key="agent_run", placeholder="32 位 run_id").strip()
        valid = bool(re.fullmatch("[0-9a-f]{32}", run_id))
        if run_id and not valid:
            st.warning("请输入小写十六进制研究编号，不能输入文件路径。")
        receipt = _check(service, run_id if valid else "")
        if receipt:
            other = st.text_input("另一份报告编号（可选）", key="agent_other").strip()
            if st.button("检查两份研究是否可比", disabled=not other):
                pair = service.compare_studies([run_id, other])
                if not pair.get("comparable"):
                    st.warning("无法直接比较 · " + pair["status"] + " · " + " / ".join(pair.get("differences", [])))
                st.json(pair, expanded=False)
    with right:
        st.subheader("2　复制给宿主")
        host = st.radio("选择客户端", ["Codex", "Claude Code", "OpenCode"], horizontal=True)
        task = st.selectbox("选择技能", list(TASKS))
        skill, prompt = TASKS[task]
        prefix = {"Codex": "$", "Claude Code": "/", "OpenCode": "使用 "}[host]
        target = "ARCHIVE" if task == "历史成分" else "MARKET"
        uses_id = task not in ("比较与筛选", "前向观察")
        if receipt and uses_id and (task == "报告核验" or receipt["kind"] == target):
            prompt = f"研究编号 {run_id}。{prompt}"
        elif uses_id:
            st.caption("当前没有选中匹配的已核验研究。请先选择报告，或在宿主中指明研究编号。")
        st.code(f"{prefix}{skill} {prompt}", language=None, wrap_lines=True)
        st.caption("页面仅生成示例。复制到可信项目后再发送，注意宿主模型的数据使用范围。")
        if st.button("查看独立观察日历"):
            st.json(service.archive_forward(), expanded=False)
    if receipt and receipt["kind"] == "MARKET" and receipt["study_status"] == "COMPLETED":
        st.divider()
        st.subheader("在实验室复用这份快照")
        st.write("登记会保存完整股票池和 SPY 的日线。保留数据标签与时点，不导入年报，不联网，不启动试验。")
        if st.button("登记为本地价格数据集"):
            st.session_state.agent_dataset = service.register_study_dataset(run_id)
        saved = st.session_state.get("agent_dataset", {})
        if saved.get("run_id") == run_id:
            if saved["status"] == "READY":
                st.success("已登记 · " + saved["acceptance"] + " · " + saved["mode"])
                st.code(saved["dataset_id"], language=None)
                st.session_state.plan_transfer = saved
                st.button("在 AI Research 打开此数据集", on_click=_open_plan, args=(saved["dataset_id"],))
                st.caption("核对原股票池与 SPY，再决定是否冻结计划。")
            else:
                st.error("登记未完成 · " + saved["status"])
            st.json(saved, expanded=False)
