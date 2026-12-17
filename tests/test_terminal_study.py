"""Run the actual terminal and service with isolated, labelled fixture histories."""

from collections import Counter
from pathlib import Path
from threading import Event

import pytest
from test_study_workflow import CountingHistory

from alphamosaic.core import service


def test_market_study_runs_only_on_submit_then_verifies_persisted_result(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import streamlit as st
    from streamlit.testing.v1 import AppTest

    ready, release = Event(), Event()

    class ControlledHistory(CountingHistory):
        def history(self, symbol, start, end):
            ready.set()
            assert release.wait(20)
            return super().history(symbol, start, end)

    provider = ControlledHistory()
    monkeypatch.setenv("ALPHAMOSAIC_HOME", str(tmp_path))
    monkeypatch.setenv("ALPHAMOSAIC_SOURCE", "market_history")
    monkeypatch.setattr(service, "MarketDataProvider", lambda *args, **kwargs: provider)
    st.cache_resource.clear()
    try:
        source = Path(__file__).resolve().parents[1] / "src/alphamosaic/ui/app.py"
        app = AppTest.from_file(str(source), default_timeout=30).run()
        assert not app.exception
        next(b for b in app.button if b.label == "打开市场研究").click().run()
        assert not app.exception and not ready.is_set()
        assert any("100 根日线" in box.value for box in app.info)
        app.text_input[0].set_value("../bad")
        next(b for b in app.button if b.label == "开始研究").click().run()
        assert app.error and not ready.is_set()
        app.text_input[0].set_value("aaa，BBB, AAA")
        app.number_input[1].set_value(12.0)
        next(b for b in app.button if b.label == "开始研究").click().run()
        assert not app.exception and ready.wait(3)
        job = app.session_state["study_job"]
        app.run()
        assert next(b for b in app.button if b.label == "开始研究").disabled
        assert job is app.session_state["study_job"]
        release.set()
        report = job.result(timeout=30)
        assert report["acceptance"] == "FIXTURE"
        assert report["parameters"]["fee_bps"] == 12.0
        app.run()
        assert not app.exception
        assert {tab.label for tab in app.tabs} == {
            "候选与个股",
            "组合风险",
            "历史与样本外",
            "证据与下载",
        }
        assert any("INSUFFICIENT_OOS_SAMPLE" in warning.value for warning in app.warning)
        assert any("FIXTURE" in warning.value for warning in app.warning)
        assert {metric.label for metric in app.metric} >= {"年化波动率", "扣费后累计收益"}
        assert app.dataframe[0].value["股票"].tolist() == [
            item["ticker"] for item in report["ranking"]
        ]
        report_id = report["run_id"]
        next(t for t in app.text_input if "ID" in t.label).set_value(report_id)
        next(b for b in app.button if "读取报告" in b.label).click().run()
        assert not app.exception and app.session_state["study_result"] == report
        (tmp_path / "reports" / report_id / "study.json").write_text("{}", encoding="utf-8")
        next(b for b in app.button if "读取报告" in b.label).click().run()
        assert not app.exception and app.error and not app.tabs
        assert Counter(provider.calls) == Counter(["AAA", "BBB", "SPY", "QQQM"])
    finally:
        release.set()
        st.cache_resource.clear()
