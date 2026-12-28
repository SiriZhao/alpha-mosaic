"""Audit frozen simulation exits without treating a merger entitlement as a fill.

The 10-K values below are checks against primary reports, never simulation inputs.
This is an offline, post-hoc check of local research files. It cannot settle claims.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import exchange_calendars as xcals
import pandas as pd

from alphamosaic.enhanced.archive import Panel, read_panel
from scripts.legacy_events import event_review


@dataclass(frozen=True)
class FilingCheck:
    cik: int
    accession: str
    document: str
    accepted_utc: str
    assets_usd: int
    income_usd: int
    prior_income_usd: int


# Manually verified against EDGAR 10-K cover pages, income statements and balance sheets.
# Convert reported thousands or millions to USD. Acceptance times come from the filing index.
_VERIFIED = {
    "PETM-201503": FilingCheck(
        863157,
        "0000863157-14-000040",
        "petm-20140202x10k.htm",
        "2014-03-27T17:33:05Z",
        2_521_968_000,
        419_520_000,
        389_529_000,
    ),
    "LO-201506": FilingCheck(
        1424847,
        "0001193125-15-044488",
        "d838194d10k.htm",
        "2015-02-11T23:13:31Z",
        3_508_000_000,
        1_187_000_000,
        1_180_000_000,
    ),
    "ALTR-201512": FilingCheck(
        768251,
        "0000768251-15-000008",
        "altera10k12312014.htm",
        "2015-02-13T20:48:54Z",
        5_674_226_000,
        472_658_000,
        440_065_000,
    ),
    "ARG-201605": FilingCheck(
        804212,
        "0000804212-15-000014",
        "arg-3311510xk.htm",
        "2015-05-27T21:18:18Z",
        5_973_610_000,
        368_086_000,
        350_784_000,
    ),
    "HAR-201703": FilingCheck(
        800459,
        "0001564590-16-024079",
        "har-10k_20160630.htm",
        "2016-08-11T20:30:01Z",
        6_054_042_000,
        361_734_000,
        342_680_000,
    ),
    "BCR-201712": FilingCheck(
        9892,
        "0001193125-17-040742",
        "d298442d10k.htm",
        "2017-02-13T22:11:08Z",
        5_306_100_000,
        531_400_000,
        135_400_000,
    ),
    "MON-201806": FilingCheck(
        1110783,
        "0001110783-17-000187",
        "mon-20170831x10k.htm",
        "2017-10-27T18:29:39Z",
        21_333_000_000,
        2_260_000_000,
        1_336_000_000,
    ),
    "FLIR": FilingCheck(
        354908,
        "0000354908-21-000016",
        "flir-20201231.htm",
        "2021-02-25T17:36:28Z",
        3_252_348_000,
        212_584_000,
        171_597_000,
    ),
    "K": FilingCheck(
        55067,
        "0001628280-25-007118",
        "k-20241228.htm",
        "2025-02-21T21:16:13Z",
        15_628_000_000,
        1_343_000_000,
        951_000_000,
    ),
    "RAI-201707": FilingCheck(
        1275283,
        "0001564590-17-001245",
        "rai-10k_20161231.htm",
        "2017-02-09T13:20:36Z",
        51_095_000_000,
        6_073_000_000,
        3_253_000_000,
    ),
    "ESRX-201812": FilingCheck(
        1532063,
        "0001532063-18-000004",
        "esrx-12312017x10k.htm",
        "2018-02-27T21:32:50Z",
        54_255_800_000,
        4_517_400_000,
        3_404_400_000,
    ),
    "RTN": FilingCheck(
        1047122,
        "0001047122-20-000009",
        "rtn-12312019x10k.htm",
        "2020-02-12T21:04:56Z",
        34_566_000_000,
        3_343_000_000,
        2_909_000_000,
    ),
}
_STRATEGIES = ("large_profit", "earnings_core", "core_quality")


def _sha(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _check_files(root: Path) -> dict:
    manifest = root / "complete.json"
    hashes = json.loads(manifest.read_text("utf8"))
    required = ["cases.json", "trades.csv.gz", "targets.csv.gz", "positions.csv.gz", "daily.csv"]
    for name in required:
        if hashes.get(name) != _sha(root / name):
            raise ValueError(f"research file failed integrity check: {name}")
    return {"complete.json": _sha(manifest), **{name: hashes[name] for name in required}}


def _visible(panel: Panel, signal: str, executed: str, symbol: str) -> dict:
    i = int(panel.days.searchsorted(signal))
    day = panel.date_at(i)
    mapped = panel.origin(i)
    lookup = panel.identities(i)
    cutoff = xcals.get_calendar("XNYS").session_close(day).to_pydatetime()
    filing = panel.eligible(i)[symbol]
    if (
        str(day) != signal
        or str(panel.date_at(i + 1)) != executed
        or mapped >= day
        or filing.known_at > cutoff
        or lookup[symbol] != filing.cik
        or symbol in panel.identity_conflicts(i)
    ):
        raise ValueError(f"{symbol}: inconsistent signal, identity or filing chronology")
    url = (
        f"https://www.sec.gov/Archives/edgar/data/{filing.cik}/{filing.accession.replace('-', '')}/"
    )
    verification = "ARCHIVE_ONLY"
    doc, exact, lag = None, None, None
    if symbol in _VERIFIED:
        checked = _VERIFIED[symbol]
        exact = datetime.fromisoformat(checked.accepted_utc)
        if (
            filing.cik != checked.cik
            or filing.accession != checked.accession
            or filing.assets != checked.assets_usd
            or filing.income != checked.income_usd
            or filing.prior_income != checked.prior_income_usd
            or filing.accepted_at is None
            or exact > filing.known_at
        ):
            raise ValueError(f"{symbol}: signal 10-K differs from primary document")
        lag = (filing.accepted_at - exact).total_seconds()
        if abs(lag) >= 60:
            raise ValueError(f"{symbol}: filing acceptance differs by a minute or more")
        verification = "PRIMARY_VALUES_MATCHED_MINUTE_PRECISION_ARCHIVE"
        doc = url + checked.document
    return {
        "signal_date": signal,
        "target_date": executed,
        "map_date": mapped.isoformat(),
        "cutoff": cutoff.isoformat(),
        "known_at": filing.known_at.isoformat(),
        "cik": filing.cik,
        "accession": filing.accession,
        "period": str(filing.period),
        "filed": str(filing.filed),
        "accepted_at": filing.accepted_at,
        "retrieved_at": filing.retrieved_at,
        "edgar_accepted_at": exact,
        "archive_minus_edgar_seconds": lag,
        "assets": filing.assets,
        "income": filing.income,
        "prior_income": filing.prior_income,
        "check": verification,
        "primary_report": doc,
        "index_url": url + filing.accession + "-index.htm",
    }


def audit(panel: Panel, research: Path, output: Path) -> dict:
    if output.resolve().is_relative_to(research.resolve()):
        raise ValueError("use a separate directory outside the frozen run")
    output.mkdir(parents=True, exist_ok=False)
    events = {row["symbol"]: row for row in event_review(panel)}
    rows, records = [], {}
    for strategy in _STRATEGIES:
        path = research / strategy
        hashes = _check_files(path)
        targets = pd.read_csv(path / "targets.csv.gz")
        trades = pd.read_csv(path / "trades.csv.gz")
        positions = pd.read_csv(path / "positions.csv.gz")
        daily = pd.read_csv(path / "daily.csv", index_col="date")
        cases = json.loads((path / "cases.json").read_text("utf8"))["cases"]
        exits = trades[trades.reason == "UNPRICED_LAST"]
        claims = {(r["date"], r["symbol"]): r for r in cases["base"]["assumptions"]}
        if len(exits) != len(claims) or len(exits) != cases["base"]["unpriced_exits"]:
            raise ValueError(f"{strategy}: simulated exit count mismatch")
        seen = set()
        for _, exit_row in exits.iterrows():
            symbol, day = str(exit_row["symbol"]), str(exit_row["date"])
            key = (day, symbol)
            if key in seen or key not in claims:
                raise ValueError(f"{strategy}: repeated or unknown exit")
            seen.add(key)
            event = events[symbol]
            previous = str(event["last_tradable_member"])
            target = (
                targets.loc[
                    (targets.symbol == symbol) & (targets.date < day) & (targets.target > 0)
                ]
                .sort_values("date")
                .iloc[-1]
            )
            source = _visible(panel, str(target.signal_date), str(target.date), symbol)
            held = positions[(positions.symbol == symbol) & (positions.date == previous)]
            size, last = -float(exit_row["quantity"]), float(exit_row["price"])
            gross = size * last
            if (
                len(held) != 1
                or size <= 0
                or not math.isclose(size, float(held.quantity.iloc[0]), abs_tol=1e-9)
                or not math.isclose(last, float(held.price.iloc[0]), abs_tol=1e-9)
                or not math.isclose(last, event["last_source_close"], abs_tol=1e-9)
                or not math.isclose(gross, claims[key]["last_value"], abs_tol=1e-8)
                or not previous < day <= event["index_removal"]
                or event["effective"] > day
                or event["claim_mark_to_last_quote"] is None
            ):
                raise ValueError(f"{strategy}/{symbol}: cannot reconcile exit with source quote")
            rows.append(
                {
                    "strategy": strategy,
                    "exit_date": day,
                    **event,
                    **source,
                    "target": target.target,
                    "modeled_units": size,
                    "last_mark_usd": gross,
                    "prior_nav_fraction": gross / float(daily.loc[previous, "nav"]),
                    "gross_claim_reference_usd": size * event["claim_mark_usd"],
                    "gross_mark_gap_usd": size * (event["claim_mark_usd"] - last),
                }
            )
        records[strategy] = {
            "exits": len(exits),
            "last_cagr": cases["base"]["cagr"],
            "zero_cagr": cases["loss"]["cagr"],
            "sources": hashes,
            "start": daily.index[0],
            "end": daily.index[-1],
        }
    csv = output / "exit_review.csv"
    pd.DataFrame(rows).to_csv(csv, index=False, lineterminator="\n")
    result = {
        "status": "EX_POST_ENTITLEMENT_ONLY",
        "strategies": records,
        "pit_status": "RECONSTRUCTED",
        "settlement": "NOT_VERIFIED",
        "price_model": "ADJUSTED_UNITS_NEXT_CLOSE",
        "archive": panel.digest,
        "claims_credited": False,
        "exit_review_sha256": _sha(csv),
    }
    (output / "claims.json").write_text(json.dumps(result, indent=2, allow_nan=False), "utf8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("research", type=Path)
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    destination = args.output or Path("runtime/claim-review") / uuid4().hex
    audit(read_panel(args.source, cache=args.cache), args.research, destination)
    print(destination)
