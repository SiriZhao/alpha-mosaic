"""Streamlit handoff is opt-in and keeps the verified universe intact."""

from pathlib import Path

import pytest
from test_study_workflow import CountingHistory

from alphamosaic.core.service import ApplicationService
from alphamosaic.ui.agent_workspace import PAGE, TASKS, plan_defaults


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    import streamlit as st
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("ALPHAMOSAIC_HOME", str(tmp_path))
    st.cache_resource.clear()
    app = AppTest.from_file(
        str(Path(__file__).resolve().parents[1] / "src/alphamosaic/ui/app.py"), default_timeout=40,
    )
    yield app
    st.cache_resource.clear()


def press(app, label):
    next(b for b in app.button if b.label == label).click().run()
    assert not app.exception


def test_native_handoff_templates_are_read_only(workspace, tmp_path):
    app = workspace.run()
    press(app, "打开 Agent 工作台")
    assert app.sidebar.radio[0].value == PAGE
    assert [m.value for m in app.metric] == ["10 个工具", "4 个工具", "14 个工具"]
    for name, (skill, _) in TASKS.items():
        app.selectbox[0].set_value(name).run()
        assert app.code[-1].value.startswith("$" + skill + " ")
    host = next(r for r in app.radio if r.label == "选择客户端")
    host.set_value("Claude Code").run()
    assert app.code[-1].value.startswith("/alphamosaic-forward ")
    next(r for r in app.radio if r.label == "选择客户端").set_value("OpenCode").run()
    assert app.code[-1].value.startswith("使用 alphamosaic-forward ")
    app.text_input(key="agent_run").set_value("../report").run()
    assert next(b for b in app.button if b.label == "核验整份报告").disabled
    app.text_input(key="agent_run").set_value("0" * 32).run()
    press(app, "核验整份报告")
    assert any("MISSING" in w.value for w in app.warning)
    press(app, "查看独立观察日历")
    assert "automatic_unlock" in app.json[-1].value
    assert not list(tmp_path.rglob("*.*"))


def test_select_verify_compare_then_register(workspace, tmp_path):
    service = ApplicationService(tmp_path, CountingHistory())
    one = service.study(["AAA"])["run_id"]
    two = service.study(["BBB", "AAA"])["run_id"]
    app = workspace.run()
    app.sidebar.radio[0].set_value(PAGE).run()
    next(b for b in app.button if b.label.endswith(two[:8])).click().run()
    press(app, "核验整份报告")
    app.selectbox[0].set_value("本地实验").run()
    assert two in app.code[-1].value and "FIXTURE" in app.success[0].value
    app.text_input(key="agent_other").set_value(one).run()
    press(app, "检查两份研究是否可比")
    assert any("NOT_COMPARABLE" in w.value for w in app.warning)
    assert not service.research_datasets()
    press(app, "登记为本地价格数据集")
    assert len(service.research_datasets()) == 1 and not service.research_plans()
    assert "RECONSTRUCTED_DIAGNOSTIC" in app.success[-1].value
    handoff = app.session_state["agent_dataset"]["dataset_id"]
    service.research_demo(100)
    press(app, "在 AI Research 打开此数据集")
    assert next(w for w in app.selectbox if w.label == "Plan dataset").value == handoff
    assert not app.exception
    assert next(w for w in app.multiselect if w.label == "Plan assets").value == service.verify_study(two)["universe"]
    assert next(w for w in app.selectbox if w.label == "Plan benchmark").value == "SPY"
    assert not service.research_plans()
    app.sidebar.radio[0].set_value(PAGE).run()
    app.text_input(key="agent_run").set_value(one).run()
    assert not app.success and not any(b.label == "登记为本地价格数据集" for b in app.button)


def test_partial_custom_metadata_cannot_select_nonexistent_assets():
    manifest = {"instruments": ["AAA", "SPY"], "metadata": {
        "scope": "STUDY_PRICES_AND_SPY_ONLY", "universe": ["NOPE"],
    }}
    assert plan_defaults(manifest, {}) == ([], 1)
