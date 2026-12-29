"""Prove readiness checks can never send prompts, reserve slots or disclose account metadata."""

from __future__ import annotations

import json
import subprocess
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from scripts import check_eval_hosts as check
from scripts.codex_eval import host
from scripts.codex_eval.storage import Record, Stop, digest, read


class MetadataOnly:
    def __init__(self, home: Path):
        self.calls: list[str] = []
        self.responses: Record = {
            "initialize": {"codexHome": str(home)},
            "account/read": {"account": {"type": "chatgpt", "planType": "plus", "email": "private"},
                             "requiresOpenaiAuth": True},
            "account/rateLimits/read": {
                "ordinaryUsageAllowed": True, "accountId": "private",
                "rateLimits": {"planType": "plus", "primary": {"usedPercent": 25},
                               "secondary": {"usedPercent": 40},
                               "credits": {"hasCredits": False, "unlimited": False}},
            },
            "model/list": {"data": [{"model": host.ASTRA, "id": host.ASTRA,
                                     "supportedReasoningEfforts": [{"reasoningEffort": "max"}]}]},
        }

    def request(self, method: str, **params: object) -> Record:
        self.calls.append(method)
        if method == "account/read":
            assert params == {"refreshToken": False}
        return self.responses[method]


def install_mock(monkeypatch: pytest.MonkeyPatch, home: Path) -> MetadataOnly:
    channel = MetadataOnly(home)
    monkeypatch.setattr(host, "fingerprint", lambda root: {"version": host.SUPPORTED})
    monkeypatch.setattr(host, "environment", lambda *a, **kw: ([], {"CODEX_HOME": str(home)}))
    monkeypatch.setattr(check.probe, "launch", lambda *a: nullcontext(SimpleNamespace(returncode=0)))
    monkeypatch.setattr(check.probe, "ControlChannel", lambda *a: channel)
    return channel


def test_metadata_no_quota_by_default_and_no_prompts_even_on_success(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    channel = install_mock(monkeypatch, tmp_path)
    before = check.inspect(tmp_path / "first")
    assert before["hosts"]["codex"]["reason"] == "QUOTA_READ_NOT_REQUESTED" and not channel.calls
    out = tmp_path / "second"
    result = check.inspect(out, check_quota=True)
    assert result["status"] == "METADATA_CONFIRMED"
    assert result["reserved_slots"] == 0 and result["model_turns"] == "NOT_RUN"
    assert channel.calls == list(channel.responses)
    assert set(p.name for p in out.iterdir()) == {"result.json", "receipt.json"}
    assert read(out / "receipt.json") == {"sha256": digest(read(out / "result.json"))}
    assert "private" not in json.dumps(result) and str(tmp_path) not in json.dumps(result)
    with pytest.raises(Stop, match="NEW_DIRECTORY_REQUIRED"):
        check.inspect(out)


@pytest.mark.parametrize(("fault", "expected"), [
    ("wrong_home", "HOST_HOME"), ("api", "SUBSCRIPTION_LOGIN_REQUIRED"),
    ("unknown", "INCLUDED_USAGE_UNCONFIRMED"), ("credits", "PAID_CREDITS_UNCONFIRMED"),
    ("near_limit", "WINDOW_UNAVAILABLE_OR_LOW"), ("different", "REQUIRED_MODEL_UNAVAILABLE"),
    ("tier", "REQUIRED_MODEL_UNAVAILABLE"), ("effort", "REQUIRED_MODEL_UNAVAILABLE"),
])
def test_metadata_reuses_exact_dispatch_gate_without_starting_thread(
    tmp_path: Path, fault: str, expected: str,
) -> None:
    metadata = MetadataOnly(tmp_path)
    replies = metadata.responses
    limits = replies["account/rateLimits/read"]
    model = replies["model/list"]["data"][0]
    if fault == "wrong_home":
        replies["initialize"]["codexHome"] = str(tmp_path / "outside")
    elif fault == "api":
        replies["account/read"]["account"]["type"] = "apiKey"
    elif fault == "unknown":
        limits["ordinaryUsageAllowed"] = None
    elif fault == "credits":
        limits["rateLimits"]["credits"]["hasCredits"] = True
    elif fault == "near_limit":
        limits["rateLimits"]["primary"]["usedPercent"] = 90
    elif fault == "different":
        model["id"] = "other"
    elif fault == "tier":
        model["defaultServiceTier"] = "priority"
    else:
        model["supportedReasoningEfforts"] = []
    with pytest.raises(Stop, match=expected):
        check.metadata(cast(check.probe.ControlChannel, metadata), tmp_path)
    assert metadata.calls == list(replies)[:len(metadata.calls)]


def test_isolated_login_failure_does_not_start_app_server_or_consume_slot(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    channel = install_mock(monkeypatch, tmp_path)

    def missing(root: Path, live: bool) -> None:
        assert live and (root / "project/.git").is_dir()
        raise Stop("ISOLATED_CHATGPT_LOGIN_UNAVAILABLE")

    monkeypatch.setattr(host, "environment", missing)
    monkeypatch.setattr(check.probe, "launch", lambda *a: pytest.fail("must not start"))
    result = check.inspect(tmp_path / "offline", check_quota=True)
    assert result["hosts"]["codex"]["isolated_login"] == "UNAVAILABLE" and not channel.calls
    assert result["hosts"]["codex"]["quota"] == "NOT_CHECKED"
    assert result["reserved_slots"] == 0 and result["status"] == "BLOCKED"
    assert "opencode" not in result["hosts"]


def test_opencode_provider_listing_never_confirms_subscription(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(check.opencode_probe, "executable", lambda: Path("opencode"))

    def listing(cmd: list[str], project: Path, env: dict[str, str]) -> str:
        assert cmd[-1] == "--pure" and project == tmp_path / "project"
        assert env["OPENCODE_DISABLE_DEFAULT_PLUGINS"] == env["OPENCODE_DISABLE_MODELS_FETCH"] == "1"
        return check.opencode_probe.VERSION if "--version" in cmd else "private\n1 credential"

    def models(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        assert cmd[1:] == ["models", "openai", "--pure"]
        return subprocess.CompletedProcess(cmd, 0, b"openai/listed", b"")

    monkeypatch.setattr(check.probe, "run", listing)
    monkeypatch.setattr(check.subprocess, "run", models)
    response = check.opencode(tmp_path)
    assert response["openai_provider"] == "LISTED"
    assert response["status"] == "BLOCKED" and response["reason"] == "INCLUDED_USAGE_UNCONFIRMED"
    assert "private" not in json.dumps(response)


def test_output_never_enters_a_run(tmp_path: Path) -> None:
    (tmp_path / "manifest.json").write_text("{}")
    with pytest.raises(Stop, match="PRIVATE_OUTPUT_REQUIRED"):
        check.inspect(tmp_path / "unwanted")
    assert not (tmp_path / "unwanted").exists()
