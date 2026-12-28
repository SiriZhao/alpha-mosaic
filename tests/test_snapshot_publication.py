"""An ordinary Windows progress reader must not invalidate a long-running study."""

import json
import os
from pathlib import Path

import pytest

from alphamosaic.common import locking
from alphamosaic.enhanced.store import _atomic


@pytest.mark.skipif(os.name != "nt", reason="Windows denies delete sharing by default")
def test_open_windows_reader_can_release_while_publishing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "progress.json"
    _atomic(target, {"step": 7})
    with target.open("rb") as reader:

        def release_reader(delay: float) -> None:
            assert delay > 0
            assert json.loads(reader.read()) == {"step": 7}
            reader.close()

        monkeypatch.setattr(locking, "sleep", release_reader)
        _atomic(target, {"step": 8})
        assert reader.closed
    assert json.loads(target.read_bytes()) == {"step": 8}
    assert list(tmp_path.iterdir()) == [target]


@pytest.mark.parametrize(("errno", "attempts"), [(5, 10), (32, 10), (33, 10), (112, 1), (None, 1)])
def test_publish_is_bounded_and_retains_old_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, errno: int | None, attempts: int
) -> None:
    target = tmp_path / "progress.json"
    _atomic(target, {"step": 7})
    delays: list[float] = []
    calls: list[Path] = []

    def blocked(temporary: Path, output: Path) -> None:
        assert output == target
        calls.append(temporary)
        assert json.loads(temporary.read_bytes()) == {"step": 8}
        error = PermissionError("test lock")
        if errno is not None:
            # Linux typeshed omits this Windows-only attribute.
            monkeypatch.setattr(error, "winerror", errno, raising=False)
        raise error

    with monkeypatch.context() as scoped:
        scoped.setattr(locking.os, "replace", blocked)
        scoped.setattr(locking, "sleep", delays.append)
        with pytest.raises(PermissionError, match="test lock"):
            _atomic(target, {"step": 8})
    assert len(calls) == attempts and len(set(calls)) == 1
    assert len(delays) == attempts - 1
    assert sum(delays) < 2.2
    assert json.loads(target.read_bytes()) == {"step": 7}
    assert list(tmp_path.iterdir()) == [target]
