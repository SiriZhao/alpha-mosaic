"""A host hypothesis cannot alter observations, ranking or replay."""

import sqlite3
from contextlib import closing

from test_study_workflow import CountingHistory

from alphamosaic.core.service import ApplicationService


def test_notes_bind_citations_and_reject_tamper(tmp_path):
    market = CountingHistory()
    service = ApplicationService(tmp_path, market)
    assert service.research_recall()["studies"] == []
    study = service.study(["AAA", "BBB"])
    run = study["run_id"]
    calls = market.calls.copy()

    def save(text="thesis", citations=None):
        return service.research_note(run, text, "counter", "invalidation",
                                     ["overview", "stock:AAA"] if citations is None else citations)

    assert save("   ")["status"] == save("a" * 1601)["status"] == "INVALID_INPUT"
    for bad in ([], ["stock:FAKE"], ["../study.json"], ["sources"] * 15):
        assert save(citations=bad)["status"] == "INVALID_INPUT"
    assert service.research_recall("0" * 32)["status"] == "MISSING"
    assert service.research_recall(run, -1)["status"] == "INVALID_INPUT"
    first = save()
    assert first["status"] == "SAVED" and first["kind"] == "MODEL_INFERENCE"
    assert save(citations=["stock:AAA", "overview", "overview"]) == first
    for i in range(3):
        save(text=f"view {i}")
    reloaded = ApplicationService(tmp_path, market)
    page = reloaded.research_recall(run)
    assert len(page["notes"]) == 3 and page["more_available"]
    assert reloaded.research_recall(run, 3)["notes"][0]["note_id"] == first["note_id"]
    assert reloaded.study_report(run) == study and market.calls == calls
    with closing(sqlite3.connect(tmp_path / "host-notes.sqlite")) as db, db:
        db.execute("UPDATE notes SET body='{}'")
    assert reloaded.research_recall(run)["status"] == "FAILED"
    assert reloaded.study_report(run) == study
    (tmp_path / "reports" / run / "study.md").write_bytes(b"bad")
    assert reloaded.research_recall()["unverified_run_ids"] == [run]
    assert save()["status"] == "FAILED"
    assert reloaded.research_recall(run)["status"] == "FAILED"
