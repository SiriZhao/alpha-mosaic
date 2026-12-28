"""Safety checks for the optional optimizer and fixed local acceptance workflow."""

from __future__ import annotations

import io
import json
import warnings
from datetime import UTC, date, datetime
from importlib.util import find_spec

import numpy as np
import pandas as pd
import pytest

from alphamosaic.core.contracts import Status, utc_now
from alphamosaic.core.service import ApplicationService
from alphamosaic.integrations import openbb_worker
from alphamosaic.portfolio.pypfopt_adapter import PyPortfolioOptAdapter
from alphamosaic.providers.openbb import OpenBBDataProvider, _worker_error
from scripts.adapter_acceptance import _guards, _openbb, _portfolio, _quantstats, _reference

_DATES = [date(2024, 1, d) for d in range(1, 7)]
_PRICES = {"A": [10, 11, 10, 13, 14, 12], "B": [2, 3, 2, 4, 3, 2], "C": [5, 4, 5, 3, 6, 4]}


@pytest.mark.parametrize(
    "value", [float("nan"), float("inf"), -float("inf"), 0, -1, True, False, "10", None, 10**400]
)
def test_bad_observations_blocked_before_solver(value):
    prices = {**_PRICES, "A": [10, 11, value, 13, 14, 12]}
    with pytest.raises(ValueError, match="finite positive"):
        PyPortfolioOptAdapter().optimize_min_volatility(prices, _DATES)


@pytest.mark.parametrize("bounds", [(0.5, 0.6), (0, 0.25), (True, 1), (0, float("nan")), (0, None)])
def test_invalid_bounds_rejected_before_solver(bounds):
    with pytest.raises(ValueError, match="weight bounds"):
        PyPortfolioOptAdapter().optimize_min_volatility(
            _PRICES, _DATES, lower_bound=bounds[0], upper_bound=bounds[1]
        )


@pytest.mark.parametrize("dates", [_DATES[::-1], [_DATES[0]] * 6, [None] * 6, _DATES[:-1]])
def test_unaligned_or_invalid_dates_rejected_before_solver(dates):
    with pytest.raises(ValueError, match="date"):
        PyPortfolioOptAdapter().optimize_min_volatility(_PRICES, dates)


def test_application_rejects_invalid_inputs(tmp_path):
    result = _guards(ApplicationService(home=tmp_path))
    assert result["status"] == "PASSED"
    assert result["evidence"] == "NEGATIVE_TEST_SYNTHETIC"


def test_network_default_does_not_call_worker(monkeypatch, tmp_path):
    def blocked(*args, **kwargs):
        pytest.fail("network access is opt-in")

    monkeypatch.setattr("alphamosaic.providers.openbb.OpenBBDataProvider._request", blocked)
    result = _openbb(tmp_path, False)
    assert result["status"] == "NOT_RUN"
    assert not result["history"]


@pytest.mark.parametrize(
    ("issue", "category", "reason"),
    [
        ("429 Too Many Requests", Status.QUOTA, "RATE_LIMIT"),
        ("Operation timed out", Status.TIMEOUT, "TIMEOUT"),
        ("Cannot connect to host ssl:default [getaddrinfo failed]", Status.NETWORK_ERROR, "DNS"),
        ("certificate verify failed", Status.NETWORK_ERROR, "TLS"),
        ("403 Forbidden", Status.NETWORK_ERROR, "HTTP_403"),
        ("unexpected SDK failure", Status.UNAVAILABLE, "UPSTREAM_FAILURE"),
        ("No historical prices were found for AAA.", Status.EMPTY, "NO_HISTORY"),
    ],
)
def test_wrapped_openbb_failure_is_typed_and_private(
    monkeypatch, capsys, tmp_path, issue, category, reason
):
    request = {"runtime": str(tmp_path), "timeout": 5}
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(request)))
    monkeypatch.setattr(openbb_worker, "initialize", lambda *a: None)

    async def failed(request):
        warnings.warn(
            f"No historical prices were returned for AAA. {issue} "
            "https://fake.invalid/?private=NOT_PUBLIC Cookie: NOT_PUBLIC",
            stacklevel=1,
        )
        raise ValueError("No historical prices were returned for any symbol. NOT_PUBLIC")

    monkeypatch.setattr(openbb_worker, "execute", failed)
    openbb_worker.main()
    output = capsys.readouterr()
    assert "NOT_PUBLIC" not in output.out + output.err
    worker = json.loads(output.out)
    assert worker == {"status": "ERROR", "error_type": category.value, "error": reason}
    response, status = _worker_error(worker)
    assert status == category
    assert response["diagnostics"] == [f"{category.value} {reason}"]


def test_worker_error_cannot_publish_legacy_headers_or_query_strings():
    raw = {
        "status": "ERROR",
        "error_type": "OldError",
        "error": "429 https://fake.invalid/?private=NOT_PUBLIC Cookie: NOT_PUBLIC",
    }
    data, status = _worker_error(raw)
    assert status == Status.QUOTA
    assert "NOT_PUBLIC" not in json.dumps(data)


def test_normalization_rejects_untrusted_field_without_echo(monkeypatch, tmp_path):
    provider = OpenBBDataProvider(tmp_path)
    now = utc_now()
    response = {
        "rows": [{"date": "NOT_PUBLIC"}],
        "profile": [{"symbol": "AAA", "name": "Fixture", "exchange": "NYSE"}],
    }
    monkeypatch.setattr(provider, "_request", lambda *a, **k: (response, now, now, Status.OK))
    result = provider.history("AAA", _DATES[0], _DATES[-1])
    assert result.status == Status.INVALID_DATA
    assert not result.bars
    assert "NOT_PUBLIC" not in result.model_dump_json()
    with pytest.raises(ValueError, match="valid symbol"):
        provider.history("BAD?NOT_PUBLIC", _DATES[0], _DATES[-1])


@pytest.mark.parametrize(
    ("ratio_period", "ratio_symbol", "expected"),
    [("2024-12-31", "AAA", True), ("2023-12-31", "AAA", False), ("2024-12-31", "BBB", False)],
)
async def test_nasdaq_sdk_period_alignment(monkeypatch, ratio_period, ratio_symbol, expected):
    async def fetch(model, fetcher, params):
        if model == "income_statement":
            return [{"symbol": "AAA", "period_ending": "2024-12-31", "net_income": 10}]
        if model == "financial_ratios":
            return [
                {"symbol": ratio_symbol, "period_ending": ratio_period, "return_on_equity": 0.15}
            ]
        return []

    monkeypatch.setattr(openbb_worker, "fetch", fetch)
    data = await openbb_worker.execute(
        {
            "operation": "history",
            "symbol": "AAA",
            "start": "2025-01-02",
            "end": "2025-12-31",
            "fundamentals": True,
        }
    )
    assert data["fundamentals"]["date"] == "2024-12-31"
    assert data["fundamentals"]["net_income"] == 10
    assert ("return_on_equity" in data["fundamentals"]) is expected
    assert bool(data["diagnostics"]) != expected


async def test_quota_while_fetching_fundamentals_skips_next_request(monkeypatch):
    calls = []

    async def fetch(model, fetcher, params):
        calls.append(model)
        if model == "income_statement":
            raise ValueError("HTTP 429 Cookie: NOT_PUBLIC")
        return []

    monkeypatch.setattr(openbb_worker, "fetch", fetch)
    data = await openbb_worker.execute(
        {
            "operation": "history",
            "symbol": "AAA",
            "start": "2025-01-02",
            "end": "2025-12-31",
            "fundamentals": True,
        }
    )
    assert "financial_ratios" not in calls
    assert data["diagnostics"] == ["income_statement: QUOTA RATE_LIMIT"]
    assert "NOT_PUBLIC" not in str(data)


def test_short_history_preserved_but_never_reported_valid(monkeypatch, tmp_path):
    provider = OpenBBDataProvider(tmp_path)
    now = datetime(2026, 1, 5, tzinfo=UTC)
    rows = [
        {"date": f"2025-12-{day}", "open": 3, "high": 5, "low": 2, "close": 4, "volume": 2000}
        for day in (24, 26, 29, 30, 31)
    ]
    response = {
        "rows": rows,
        "profile": [{"symbol": "AAA", "name": "Fixture", "exchange": "NYSE"}],
    }
    monkeypatch.setattr(provider, "_request", lambda *a, **k: (response, now, now, Status.OK))
    batch = provider.history("AAA", date(2025, 1, 2), date(2025, 12, 31))
    assert batch.status == batch.evidence[0].status == Status.PARTIAL
    assert len(batch.bars) == 5 and not provider.health().data_validated
    assert {"TRUNCATED_HISTORY", "INSUFFICIENT_HISTORY"}.issubset(batch.evidence[0].diagnostics)
    rows[0]["currency"] = "EUR"
    bad = provider.history("AAA", date(2025, 1, 2), date(2025, 12, 31))
    assert bad.status == Status.INVALID_DATA and not bad.bars


@pytest.mark.parametrize(
    ("period", "expected"),
    [("2026-09-26", "POST_HISTORY_PERIOD"), ("2024-12-31", "PUBLICATION_TIME_UNVERIFIED")],
)
def test_latest_financials_never_backdated_into_history(monkeypatch, tmp_path, period, expected):
    provider = OpenBBDataProvider(tmp_path, fundamentals=True)
    now = datetime(2026, 12, 24, tzinfo=UTC)
    payload = {
        "profile": [{"symbol": "AAA", "name": "Fixture", "exchange": "NYSE"}],
        "rows": [
            {"date": "2025-12-31", "open": 3, "high": 5, "low": 2, "close": 4, "volume": 1000}
        ],
        "fundamentals": {"date": period, "revenue": 50000},
    }
    monkeypatch.setattr(provider, "_request", lambda *a, **k: (payload, now, now, Status.OK))
    result = provider.history("AAA", date(2025, 1, 2), date(2025, 12, 31))
    assert result.status == Status.PARTIAL and result.fundamentals is None
    assert expected in result.evidence[0].diagnostics
    assert result.evidence[0].provenance["withheld_fiscal_period"] == period
    assert "50000" not in result.model_dump_json()


def test_current_filing_known_only_at_retrieval(monkeypatch, tmp_path):
    provider = OpenBBDataProvider(tmp_path, fundamentals=True)
    now = datetime(2026, 1, 1, tzinfo=UTC)
    payload = {
        "profile": [{"symbol": "AAA", "name": "Fixture", "exchange": "NYSE"}],
        "rows": [
            {"date": "2025-12-31", "open": 3, "high": 5, "low": 2, "close": 4, "volume": 1000}
        ],
        "fundamentals": {"date": "2025-09-30", "revenue": 50_000},
    }
    monkeypatch.setattr(provider, "_request", lambda *a, **k: (payload, now, now, Status.OK))
    result = provider.history("AAA", date(2025, 1, 2), date(2025, 12, 31))
    assert result.fundamentals is not None
    assert result.fundamentals.known_at == now
    assert result.fundamentals.fiscal_period == date(2025, 9, 30)


def test_reference_retains_initial_drawdown_and_zero_variance():
    metrics = _reference(np.array([-0.1, -0.1]))
    assert metrics["return"] == pytest.approx(-0.19)
    assert metrics["max_drawdown"] == pytest.approx(-0.19)
    assert metrics["sharpe"] is None
    with pytest.raises(ValueError, match="continuous"):
        _reference(np.array([np.nan, 0.1]))


@pytest.mark.skipif(not find_spec("pypfopt"), reason="portfolio extra not installed")
def test_computed_weights_match_independent_risk_and_constraints(tmp_path):
    history = pd.DataFrame(_PRICES, index=pd.DatetimeIndex(_DATES))
    result = _portfolio(ApplicationService(home=tmp_path), history, "FIXTURE", "FIXTURE")
    assert result["status"] == "PASSED"
    assert all(result["checks"].values())
    json.dumps(result, allow_nan=False)


@pytest.mark.skipif(not find_spec("quantstats"), reason="analytics extra not installed")
def test_quantstats_against_independent_reference():
    history = pd.DataFrame(_PRICES, index=pd.DatetimeIndex(_DATES))
    result = _quantstats(history)
    assert result["status"] == "PASSED"
    json.dumps(result, allow_nan=False)
