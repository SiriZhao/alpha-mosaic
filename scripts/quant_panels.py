"""Read the pinned 2026-12 research inputs offline. No vendor values are bundled."""

from collections.abc import Iterator
from datetime import datetime
from io import StringIO
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

import exchange_calendars as xcals
import numpy as np
import pandas as pd

FRENCH = {
    "market": "F-F_Research_Data_Factors_daily_CSV",
    "industry": "10_Industry_Portfolios_Daily_CSV",
    "size_value": "6_Portfolios_2x3_daily_CSV",
    "size_momentum": "6_Portfolios_ME_Prior_12_2_Daily_CSV",
    "size_profitability": "6_Portfolios_ME_OP_2x3_daily_CSV",
}
REGIONS = ("Europe", "Japan", "Asia_Pacific_ex_Japan")
REGIONAL = {
    "market": "3_Factors_Daily_CSV",
    "size_value": "6_Portfolios_ME_BE-ME_daily_CSV",
    "size_momentum": "6_Portfolios_ME_Prior_250_20_daily_CSV",
    "size_profitability": "6_Portfolios_ME_OP_Daily_CSV",
}
SYMBOLS = "SPY XLB XLE XLF XLI XLK XLP XLU XLV XLY".split()
SSGA = "https://www.ssga.com/library-content/products/fund-data/etfs/us/"
ISHARES = {"MTUM": "251614", "QUAL": "256101", "VLUE": "251616"}
BLACKROCK = "https://www.blackrock.com/varnish-api/blk-one01-product-data/product-data/api/v1/get-fund-document?appType=PRODUCT_PAGE&appSubType=ISHARES&targetSite=us-ishares&locale=en_US&portfolioId={code}&component=fundDownload&userType=individual"
INPUTS = {
    **{f"{sym}.xls": BLACKROCK.format(code=code) for sym, code in ISHARES.items()},
    **{
        f"{name}.zip": f"https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/{name}.zip"
        for name in [
            *FRENCH.values(),
            *(f"{area}_{file}" for area in REGIONS for file in REGIONAL.values()),
        ]
    },
    **{f"{s.lower()}.xlsx": f"{SSGA}navhist-us-en-{s.lower()}.xlsx" for s in [*SYMBOLS, "XLRE"]},
    "distributions.xlsx": f"{SSGA}spdr-etf-historical-distributions.xlsx",
}


def french(root: Path, label: str, region: str = "US") -> pd.DataFrame:
    stem = FRENCH[label] if region == "US" else f"{region}_{REGIONAL[label]}"
    with ZipFile(root / f"{stem}.zip") as archive:
        (member,) = archive.infolist()
        if member.file_size > 12_000_000:
            raise ValueError("oversized CSV")
        lines = archive.read(member).decode("latin1").splitlines()
    header = next(i for i, line in enumerate(lines) if line.startswith(","))
    if label != "market" and "Average Value Weighted Returns" not in " ".join(
        lines[header - 2 : header]
    ):
        raise ValueError("expected first value-weighted panel")
    # The profitability file says Monthly in the heading. Check the actual
    # eight-digit dates against the daily market calendar instead.
    end = next((i for i in range(header + 1, len(lines)) if not lines[i].strip()), len(lines))
    table = pd.read_csv(StringIO("\n".join(lines[header:end])), index_col=0)
    dates = pd.to_datetime(table.index.astype(str), format="%Y%m%d")
    if not dates.is_unique or not dates.is_monotonic_increasing:
        raise ValueError("invalid daily portfolio dates")
    table.index = dates
    start = "1964" if region == "US" else "1991"
    table = table.loc[start:"2025"]
    if table.isin([-99.99, -999]).any().any() or not np.isfinite(table.to_numpy()).all():
        raise ValueError("missing daily portfolio returns")
    if label == "market":
        table = (table["Mkt-RF"] + table["RF"]).to_frame(f"{region}_market")
    if table.shape[1] != {"market": 1, "industry": 10}.get(label, 6):
        raise ValueError("unexpected portfolio count")
    return table / 100


def _sheet(path: Path) -> Iterator[dict[str, str]]:
    """Read only text/numeric cells from the two known issuer templates."""
    with ZipFile(path) as book:

        def xml(member: str) -> ElementTree.Element:
            if book.getinfo(member).file_size > 20_000_000:
                raise ValueError("oversized sheet")
            return ElementTree.fromstring(book.read(member))

        strings = ["".join(n.itertext()) for n in xml("xl/sharedStrings.xml")]
        for row in xml("xl/worksheets/sheet1.xml").findall(".//{*}row"):
            cells = {}
            for cell in row.findall("{*}c"):
                raw = cell.findtext("{*}v")
                if raw:
                    value = strings[int(raw)] if cell.get("t") == "s" else raw
                    cells[cell.attrib["r"].rstrip("0123456789")] = value.strip()
            if cells:
                yield cells


def _nav(root: Path, symbol: str) -> pd.Series:
    rows = _sheet(root / f"{symbol.lower()}.xlsx")
    next(rows)
    if next(rows)["B"] != symbol or next(rows)["B"] != "NAV":
        raise ValueError("unexpected NAV metadata")
    values = {}
    for row in rows:
        if not {"A", "B", "C", "D"} <= row.keys():
            continue
        day = datetime.strptime(row["A"], "%d-%b-%Y")
        if day in values:
            raise ValueError("duplicate NAV")
        values[day] = float(row["B"])
    result = pd.Series(values, dtype=float).sort_index()
    if (result <= 0).any() or not np.isfinite(result.to_numpy()).all():
        raise ValueError("invalid NAV")
    return result


def spdr(root: Path) -> pd.DataFrame:
    # Explicit bounds cover historical sessions outside the default calendar range.
    calendar = xcals.get_calendar("XNYS", start="2003-12-01", end="2026-01-15")
    dates = calendar.sessions_in_range("2004-01-01", "2025-12-31")
    nav = pd.DataFrame({s: _nav(root, s).reindex(dates) for s in SYMBOLS})
    if np.isnan(nav.to_numpy()).any():
        raise ValueError("missing trading-session NAV")
    split = pd.DataFrame(1.0, index=dates, columns=nav.columns)
    split.loc["2025-12-05", ["XLB", "XLE", "XLK", "XLU", "XLY"]] = 2.0
    income = pd.DataFrame(0.0, index=dates, columns=nav.columns)
    rows = _sheet(root / "distributions.xlsx")
    header = next(rows)
    if [header[k] for k in "BDGHI"] != [
        "TICKER",
        "EX-DATE",
        "DIVIDEND ($)",
        "SHORT TERM CAPITAL GAIN ($)",
        "LONG TERM CAPITAL GAIN ($)",
    ]:
        raise ValueError("unexpected distribution columns")
    seen = set()
    for row in rows:
        s = row.get("B", "")
        if s not in SYMBOLS:
            continue
        day = datetime.strptime(row["D"], "%m/%d/%Y")
        if not 2004 <= day.year <= 2025:
            continue
        if day not in dates or (s, day) in seen:
            raise ValueError("unaligned or duplicate distribution")
        seen.add((s, day))
        amount = float(row["G"])
        if s == "XLF" and day == datetime(2016, 9, 19):
            # In-kind distribution, units of XLRE per XLF, NOT dollars.
            if amount != 0.139146:
                raise ValueError("XLF distribution source changed")
            amount *= float(_nav(root, "XLRE").loc[day])
        income.loc[day, s] = amount + sum(float(row[k]) for k in ("H", "I") if row.get(k))
    if any((income.loc[str(year)].to_numpy().sum(axis=0) <= 0).any() for year in range(2004, 2026)):
        raise ValueError("incomplete distribution coverage")
    returns = ((nav * split + income) / nav.shift() - 1).iloc[1:]
    if (returns.abs() > 0.25).any().any():
        raise ValueError("review split or outlier before evaluation")
    return returns


def _issuer_sheet(text: str, name: str) -> list[list[str]]:
    # The separate disclaimer sheet contains a URL with unescaped ampersands.
    # Parse only the named table without editing any values.
    part = text.split(f'<ss:Worksheet ss:Name="{name}">', 1)[1].split("</ss:Worksheet>", 1)[0]
    sheet = ElementTree.fromstring(
        '<ss:Worksheet xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">'
        + part
        + "</ss:Worksheet>"
    )
    return [
        [n.findtext("{*}Data") or "" for n in row.findall("{*}Cell")]
        for row in sheet.findall(".//{*}Row")
    ]


def style_funds(root: Path, spy: pd.Series) -> pd.DataFrame:
    reference = spy.loc["2014":"2025"]
    series = {"SPY": reference.iloc[1:]}
    for symbol in ISHARES:
        text = (root / f"{symbol}.xls").read_text(encoding="utf-8")
        history = _issuer_sheet(text, "Historical")
        performance = _issuer_sheet(text, "Performance")
        if (
            history[0][1:3] != ["NAV per Share", "Ex-Dividends"]
            or performance[4][1] != "Monthly Total (NAV) Return"
        ):
            raise ValueError("unexpected iShares fund format")
        # Pinned split-adjusted NAVs. '--' is the issuer's no-distribution
        # marker. Reconcile the reconstruction with a separate monthly table.
        dates = pd.to_datetime([r[0] for r in history[1:]], format="%b %d, %Y")
        nav = pd.Series([float(r[1]) for r in history[1:]], index=dates).reindex(reference.index)
        cash = pd.Series(
            [0.0 if r[2] == "--" else float(r[2]) for r in history[1:]], index=dates
        ).reindex(reference.index)
        if (
            not np.isfinite(nav.to_numpy()).all()
            or not np.isfinite(cash.to_numpy()).all()
            or (nav <= 0).any()
        ):
            raise ValueError("missing or invalid fund observations")
        ret = ((nav + cash) / nav.shift() - 1).iloc[1:]
        monthly = (1 + ret).resample("ME").prod().iloc[1:] - 1
        reported = pd.Series(
            {pd.Timestamp(d): float(v) / 100 for d, v in performance[5:] if v != "--"}
        ).reindex(monthly.index)
        if (
            len(monthly) != 143
            or not np.isfinite(reported.to_numpy()).all()
            or (monthly - reported).abs().max() > 0.0002
        ):
            raise ValueError("monthly NAV reconciliation outside 2 bp")
        series[symbol] = ret
    return pd.DataFrame(series)


def panels(root: Path) -> Iterator[tuple[str, pd.DataFrame]]:
    funds = spdr(root)
    yield "spdr", funds
    spy = funds["SPY"]
    if not isinstance(spy, pd.Series):
        raise ValueError("ambiguous SPY column")
    yield "style_funds", style_funds(root, spy)
    for region in ("US", *REGIONS):
        market = french(root, "market", region)
        high = []
        for label in FRENCH if region == "US" else REGIONAL:
            if label == "market":
                continue
            table = french(root, label, region)
            if not table.index.equals(market.index):
                raise ValueError(f"unaligned market and {label} for {region}")
            key = label if region == "US" else f"{region}/{label}"
            yield key, pd.concat([market, table], axis=1)
            if label != "industry":
                # The international operating profitability files label OP/BE as BO.
                tag = {
                    "size_value": "BM",
                    "size_momentum": "PRIOR",
                    "size_profitability": "OP" if region == "US" else "BO",
                }[label]
                high.append(table[[f"SMALL Hi{tag}", f"BIG Hi{tag}"]])
        yield f"{region}/high_groups", pd.concat([market, *high], axis=1)
