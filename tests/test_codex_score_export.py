"""Test portable offline audit copies against accidental inclusion, loss and tampering."""

from __future__ import annotations

import io
import json
import stat
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from test_codex_score_audit import build_score

from scripts import check_codex_scores as audit
from scripts import export_codex_scores as kit
from scripts.codex_eval.storage import ROOT, digest, file_hash, read


@pytest.fixture(scope="module")
def inputs(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str, Path, str]:
    folder = tmp_path_factory.mktemp("scores")
    first = build_score(folder / "first")
    second = build_score(folder / "second", first.parents[1])
    for path in (first, second):
        # Out-of-scope host artifacts must never be copied.
        (path.parents[1] / "unrelated.json").write_text("not for export")
        (path / "summary.md").write_text("untrusted summary")
    return first, file_hash(first / "receipt.json"), second, file_hash(second / "receipt.json")


def test_paired_relocations_are_identical_and_preserve_zero_call_logs(
    inputs: tuple[Path, str, Path, str], tmp_path: Path,
) -> None:
    a, b = tmp_path / "copy A", tmp_path / "copy B"
    report = kit.pack(a, *inputs)
    assert report == kit.pack(b, *inputs) == read(b / "verification.json")
    data = (a / "evidence.zip").read_bytes()
    assert data == (b / "evidence.zip").read_bytes()
    assert report == kit.verify(data, digest(data))
    assert report["model"] == "MODEL_NOT_RUN" and report["gate"] == "HOLD"
    assert report["pairs"] == {audit.OFFLINE: 0, audit.REAL: 0}
    assert report["empty_events"] == 2 and report["counts"] == {"initial": 1, "candidate": 1}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert sum(s.endswith("/events/") for s in z.namelist()) == 2
        assert all(s.endswith((".json", "/events/", ".py", "README.md")) for s in z.namelist())
        assert not any(v in name for name in z.namelist()
                       for v in ("unrelated", "summary", "project", ".codex", "research/", "home/"))
        assert z.testzip() is None
    with pytest.raises(audit.Inconsistent, match="NEW_PRIVATE_DIRECTORY"):
        kit.pack(a, *inputs)
    assert (a / "evidence.zip").read_bytes() == data


def test_single_score_cli_verifies_without_site_packages_and_returns_redacted_errors(
    inputs: tuple[Path, str, Path, str], tmp_path: Path,
) -> None:
    dest = tmp_path / "only"
    args = [sys.executable, "-B", "-S", "-m", "scripts.export_codex_scores"]
    create = subprocess.run([*args, "pack", "--initial", str(inputs[0]), "--initial-sha256",
                             inputs[1], "--out", str(dest)], capture_output=True, cwd=ROOT, timeout=30)
    assert create.returncode == 0, create.stdout
    archive = dest / "evidence.zip"
    for pin, code in ((file_hash(archive), 0), ("0" * 64, 3)):
        checked = subprocess.run([*args, "verify", "--archive", str(archive), "--archive-sha256", pin],
                                 capture_output=True, cwd=ROOT, timeout=30)
        assert checked.returncode == code and not checked.stderr
        assert str(dest).encode() not in checked.stdout
        if code:
            assert json.loads(checked.stdout) == {"status": "REJECTED", "reason": "ARCHIVE_PIN_OR_SIZE"}
        else:
            assert checked.stdout == create.stdout


def test_source_pins_roles_and_private_boundary(inputs: tuple[Path, str, Path, str], tmp_path: Path) -> None:
    out = tmp_path / "bundle"
    first, pin, second, other = inputs
    with pytest.raises(audit.Inconsistent, match="UNEXPECTED_RECEIPT"):
        kit.pack(out, first, "a" * 64)
    with pytest.raises(audit.Inconsistent, match="RECEIPT_PINS_REQUIRED"):
        kit.pack(out, first, pin, second)
    with pytest.raises(audit.Inconsistent, match="WRONG_ROLE"):
        kit.pack(out, second, other)
    with pytest.raises(audit.Inconsistent, match="NEW_PRIVATE_DIRECTORY"):
        kit.pack(first / "bundle", first, pin)
    (tmp_path / ".git").mkdir()
    with pytest.raises(audit.Inconsistent, match="PRIVATE_OUTPUT_REQUIRED"):
        kit.pack(out, first, pin)
    assert not out.exists()


@pytest.mark.parametrize("label", ["MEASURED", "PARTIAL", "PARTIAL_UNCONFIRMED_TURN"])
def test_never_export_real_subject_evidence(
    inputs: tuple[Path, str, Path, str], label: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    first, pin, *_ = inputs
    report, state = audit.verify(first, pin)
    report["model"] = label
    monkeypatch.setattr(audit, "verify", lambda *args: (report, state))
    with pytest.raises(audit.Inconsistent, match="REAL_EVIDENCE_FORBIDDEN"):
        kit.select(first, pin)


@pytest.mark.parametrize("key", ["../outside.json", "/tmp/index.json", "initial/.codex/config.toml",
                                 "initial/attempts/" + "0" * 32 + "/turn-0.json",
                                 "initial/cells/" + "1" * 32 + "/events/untrusted.log",
                                 "initial/manifest.json:alternate", "initial\\bank.json"])
def test_unknown_members_rejected_before_write(tmp_path: Path, key: str) -> None:
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr(key, b"{}")
    with pytest.raises(audit.Inconsistent, match="UNSAFE_MEMBER"):
        kit.unpack(stream.getvalue(), tmp_path)
    assert not list(tmp_path.iterdir())


def test_zip_links_and_duplicate_entries_are_rejected(tmp_path: Path) -> None:
    link = zipfile.ZipInfo("initial/bank.json")
    link.external_attr = (stat.S_IFLNK | 0o600) << 16
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr(link, "elsewhere")
    with pytest.raises(audit.Inconsistent, match="UNSAFE_MEMBER"):
        kit.unpack(stream.getvalue(), tmp_path)
    with zipfile.ZipFile(stream, "a") as archive, pytest.warns(UserWarning, match="Duplicate name"):
        archive.writestr(link, "elsewhere")
    with pytest.raises(audit.Inconsistent, match="DUPLICATE_OR_EMPTY"):
        kit.unpack(stream.getvalue(), tmp_path)


@pytest.mark.parametrize("data", [b'{"api_key":"invalid"}', b'{"pa\\u0073sword":"invalid"}',
                                   b'{"url":"https://test:invalid@example.invalid"}'])
def test_sensitive_content_is_refused_inside_an_allowed_file(data: bytes) -> None:
    with pytest.raises(audit.Inconsistent, match="POSSIBLE_CREDENTIAL"):
        kit.accepted("initial/manifest.json", data)


@pytest.mark.parametrize("change", ["directory", "checker", "counts", "extra", "trace"])
def test_semantic_recheck_even_after_zip_is_rewritten(
    inputs: tuple[Path, str, Path, str], change: str,
) -> None:
    files, _ = kit.select(*inputs)
    if change == "directory":
        del files[next(k for k in files if k.endswith("/events/"))]
    elif change == "checker":
        files["check_codex_scores.py"] = b"raise AssertionError('never execute archive contents')"
    elif change == "counts":
        files["index.json"] = files["index.json"].replace(b'"candidate": 1', b'"candidate": 2')
    elif change == "extra":
        files["initial/cells/" + "f" * 32 + "/events/"] = b""
    else:
        files[next(k for k in files if k.endswith("/trace.json"))] = b"{}"
    payload = kit.encode(files)
    with pytest.raises((audit.Inconsistent, FileNotFoundError)):
        kit.verify(payload, digest(payload))
