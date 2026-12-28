"""Post-hoc corporate-action evidence, never passed into ranking or execution.

Terms apply to ordinary unaffiliated shares, ignoring fractional settlement,
withholding and special elections. A right is neither a trade nor a receipt.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np

from alphamosaic.enhanced.archive import Panel


@dataclass(frozen=True)
class Entitlement:
    effective: str
    cash_usd: float | None
    share_ratio: float | None
    successor: str | None
    source: str
    special_terms: str = ""


def _sec(path: str) -> str:
    return "https://www.sec.gov/Archives/edgar/data/" + path


# Source of each economic term, separate from the date of index removal.
RIGHTS = {
    "AGN": Entitlement(
        "2020-05-08", 120.3, 0.866, "ABBV", _sec("1578845/000119312520137717/d927229d8k.htm")
    ),
    "AGN-201503": Entitlement(
        "2015-03-17",
        129.22,
        0.3683,
        "ACT",
        _sec("1578845/000119312515096189/d894451d8k.htm"),
        "Actavis ordinary shares",
    ),
    "ANSS": Entitlement(
        "2025-07-17",
        199.91,
        0.3399,
        "SNPS",
        _sec("883241/000114036125026139/ef20051970_8k.htm"),
        "final adjusted exchange ratio in closing filing",
    ),
    "ATVI": Entitlement(
        "2023-10-13", 95, None, None, _sec("789019/000119312523255762/d537928d8k.htm")
    ),
    "CA-201811": Entitlement(
        "2018-11-05", 44.5, None, None, _sec("356028/000119312518317918/d631849d8k.htm")
    ),
    "CB-201601": Entitlement(
        "2016-01-14",
        62.93,
        0.6019,
        "ACE",
        _sec("20171/000119312516430909/d113061d8k.htm"),
        "ACE subsequently renamed Chubb",
    ),
    "CFN-201503": Entitlement(
        "2015-03-17", 49, 0.0777, "BDX", _sec("1457543/000119312515094831/d890298d8k.htm")
    ),
    "COL-201811": Entitlement(
        "2018-11-26", 93.33, 0.37525, "UTX", _sec("1137411/000119312518334170/d598640d8k.htm")
    ),
    "CTLT": Entitlement(
        "2024-12-18", 63.5, None, None, _sec("1596783/000119312524280922/d902883d8k.htm")
    ),
    "CTXS": Entitlement(
        "2022-09-30", 104, None, None, _sec("877890/000119312522256805/d393433d8k.htm")
    ),
    "CVC-201606": Entitlement(
        "2016-06-21", 34.9, None, None, _sec("784681/000094787116001286/ss1506472_8k.htm")
    ),
    "CXO": Entitlement(
        "2021-01-15", None, 1.46, "COP", _sec("1163165/000110465921004775/tm211520d4_8k.htm")
    ),
    "DTV-201507": Entitlement(
        "2015-07-24", 28.5, 1.892, "T", _sec("1465112/000090951815000217/mm07-2415_8k.htm")
    ),
    "EMC-201609": Entitlement(
        "2016-09-07",
        24.05,
        0.11146,
        "DVMT",
        _sec("1571996/000119312516703370/d253636dex991.htm"),
        "Dell Class V tracking shares",
    ),
    "ETFC": Entitlement(
        "2020-10-02", None, 1.0432, "MS", _sec("895421/000095010320019435/dp138036_ex9901.htm")
    ),
    "FDO-201507": Entitlement(
        "2015-07-06",
        59.6,
        0.2484,
        "DLTR",
        _sec("935703/000093570315000082/dltr-2015x08x01x10q.htm"),
    ),
    "GMCR-201603": Entitlement(
        "2016-03-03", 92, None, None, _sec("909954/000110465916102088/a16-5728_1ex99d1.htm")
    ),
    "HCBK-201510": Entitlement(
        "2015-11-01",
        None,
        None,
        "MTB",
        _sec("36270/000119312515370411/d57391dex991.htm"),
        "election and proration of stock and cash",
    ),
    "HES": Entitlement(
        "2025-07-18", None, 1.025, "CVX", _sec("4447/000095014225001950/eh250651090_8k.htm")
    ),
    "INFO-202203": Entitlement(
        "2022-02-28", None, 0.2838, "SPGI", _sec("64040/000119312522056007/d321269d8k.htm")
    ),
    "JNPR": Entitlement(
        "2025-07-02", 40, None, None, _sec("1043604/000119312525154400/d912160d8k.htm")
    ),
    "LSI-201405": Entitlement(
        "2014-05-06", 11.15, None, None, _sec("703360/000119312514185188/d723241d8k.htm")
    ),
    "MJN-201706": Entitlement(
        "2017-06-15", 90, None, None, _sec("1452575/000110465917039502/a17-15238_18k.htm")
    ),
    "MRO": Entitlement(
        "2024-11-22", None, 0.255, "COP", _sec("101778/000110465924122113/tm2428994d1_8k.htm")
    ),
    "MXIM": Entitlement(
        "2021-08-26", None, 0.63, "ADI", _sec("743316/000119312521257603/d203144d8k.htm")
    ),
    "NBL": Entitlement(
        "2020-10-05", None, 0.1191, "CVX", _sec("72207/000119312520263378/d939455d8k.htm")
    ),
    "NFX-201902": Entitlement(
        "2019-02-13", None, 2.6719, "ECA", _sec("1157806/000119312519044440/d701379d8k.htm")
    ),
    "POM-201603": Entitlement(
        "2016-03-23", 27.25, None, None, _sec("1109357/000119312516515379/d142871d8k.htm")
    ),
    "PXD": Entitlement(
        "2024-05-03", None, 2.3234, "XOM", _sec("34088/000095010324006322/dp210867_8k.htm")
    ),
    "RHT": Entitlement(
        "2019-07-09", 190, None, None, _sec("1087423/000095014219001516/eh1900894_8k-rh.htm")
    ),
    "SE-201702": Entitlement(
        "2017-02-27", None, 0.984, "ENB", _sec("1394074/000119312517057880/d264789d8k.htm")
    ),
    "SIAL-201511": Entitlement(
        "2015-11-18", 140, None, None, _sec("90185/000009018515000153/exhibita.htm")
    ),
    "SNDK-201605": Entitlement(
        "2016-05-12", 67.5, 0.2387, "WDC", _sec("106040/000119312516588382/d154176d8k.htm")
    ),
    "SPLS-201709": Entitlement(
        "2017-09-12", 10.25, None, None, _sec("791519/000110465917056725/a17-21547_18k.htm")
    ),
    "TEG-201506": Entitlement(
        "2015-06-29", 18.58, 1.128, "WEC", _sec("916863/000110465915048375/a15-14886_18k12b.htm")
    ),
    "TWTR": Entitlement(
        "2022-10-27", 54.2, None, None, _sec("1418091/000119312522272772/d411753d8k.htm")
    ),
    "TWX-201806": Entitlement(
        "2018-06-14", 53.75, 1.437, "T", _sec("1105705/000095015718000694/form8-k.htm")
    ),
    "VAR": Entitlement(
        "2021-04-15", 177.5, None, None, _sec("203527/000087666121000554/ruleprovisionnotice.htm")
    ),
    "XL-201809": Entitlement(
        "2018-09-12", 57.6, None, None, _sec("875159/000087515918000068/axaclosing8-k.htm")
    ),
    "PETM-201503": Entitlement(
        "2015-03-11", 83.0, None, None, _sec("863157/000119312515087596/d887827dex991.htm")
    ),
    "LO-201506": Entitlement(
        "2015-06-12", 50.50, 0.2909, "RAI-201707", _sec("1275283/000119312515221972/d941569d8k.htm")
    ),
    "KRFT-201507": Entitlement(
        "2015-07-02",
        16.50,
        1.0,
        "KHC",
        _sec("1545158/000119312515244355/d36612d8k.htm"),
        "cash leg is a special dividend",
    ),
    "PLL-201508": Entitlement(
        "2015-08-31",
        127.20,
        None,
        None,
        "https://investors.danaher.com/2015-08-31-Danaher-Completes-Acquisition-Of-Pall-Corporation",
    ),
    "HSP-201509": Entitlement(
        "2015-09-03", 90.0, None, None, _sec("78003/000007800315000038/n8kp93.htm")
    ),
    "ALTR-201512": Entitlement(
        "2015-12-28", 54.0, None, None, _sec("768251/000119312515414631/d102231d8k.htm")
    ),
    "ADT-201604": Entitlement(
        "2016-05-02", 42.0, None, None, _sec("1546640/000119312516582209/d177489d8k.htm")
    ),
    "ARG-201605": Entitlement(
        "2016-05-23",
        143.0,
        None,
        None,
        "https://www.airliquide.com/group/press-releases-news/2016-05-23/air-liquide-completes-acquisition-airgas",
    ),
    "CPGX-201606": Entitlement(
        "2016-07-01", 25.50, None, None, _sec("1629995/000119312516639518/d221385dex991.htm")
    ),
    "HAR-201703": Entitlement(
        "2017-03-10", 112.0, None, None, _sec("800459/000119312517078968/d184457d8k.htm")
    ),
    "RAI-201707": Entitlement(
        "2017-07-25",
        29.44,
        0.526,
        "BTI",
        _sec("1275283/000119312517235158/d397089d8k.htm"),
        "BAT American depositary shares",
    ),
    "WFM-201708": Entitlement(
        "2017-08-28", 42.0, None, None, _sec("865436/000114420417045261/v474128_8k.htm")
    ),
    "BCR-201712": Entitlement(
        "2017-12-29", 222.93, 0.5077, "BDX", _sec("9892/000119312517383532/d489045d8k.htm")
    ),
    "MON-201806": Entitlement(
        "2018-06-07", 128.0, None, None, _sec("1110783/000119312518188226/d587681d8k.htm")
    ),
    "ANDV-201809": Entitlement(
        "2018-10-01",
        None,
        None,
        "MPC",
        _sec("50104/000005010418000239/andv8-kelectionoct2018.htm"),
        "election and proration: 1.87 MPC or USD 152.27",
    ),
    "AET-201811": Entitlement(
        "2018-11-28", 145.0, 0.8378, "CVS", _sec("1122304/000112230418000178/form8-k.htm")
    ),
    "ESRX-201812": Entitlement(
        "2018-12-20", 48.75, 0.2434, "CI", _sec("1739940/000114036118045479/form8k12b.htm")
    ),
    "APC-201908": Entitlement(
        "2019-08-08", 59.0, 0.2934, "OXY", _sec("797468/000079746820000004/oxy10k12-31x2019.htm")
    ),
    "TSS": Entitlement(
        "2019-09-17", None, 0.8101, "GPN", _sec("1123360/000119312519250768/d801793d8k.htm")
    ),
    "WCG": Entitlement(
        "2020-01-23", 120.0, 3.38, "CNC", _sec("1071739/000107173920000226/cnc-20200930.htm")
    ),
    "RTN": Entitlement(
        "2020-04-03", None, 2.3348, "RTX", _sec("1047122/000119312520097237/d827106d8k.htm")
    ),
    "FLIR": Entitlement(
        "2021-05-14", 28.0, 0.0718, "TDY", _sec("1094285/000119312521161542/d494339d8k.htm")
    ),
    "XLNX": Entitlement(
        "2022-02-14", None, 1.7234, "AMD", _sec("2488/000000248822000031/amd-20220214.htm")
    ),
    "DRE": Entitlement(
        "2022-10-03", None, 0.475, "PLD", _sec("783280/000110465922105242/tm2227228d1_8k.htm")
    ),
    "NLSN": Entitlement(
        "2022-10-11",
        28.0,
        None,
        None,
        "https://www.nielsen.com/news-center/2022/nielsen-announces-closing-of-transaction-with-evergreen-and-brookfield-led-consortium/",
    ),
    "ABMD": Entitlement(
        "2022-12-22",
        380.0,
        None,
        None,
        "https://www.jnj.com/media-center/press-releases/johnson-johnson-completes-acquisition-of-abiomed",
        "additional contingent value right",
    ),
    "WRK": Entitlement(
        "2024-07-05", 5.0, 1.0, "SW", _sec("1732845/000110465925031733/sw-20241231xs4.htm")
    ),
    "K": Entitlement(
        "2025-12-11", 83.50, None, None, _sec("55067/000119312525316410/xslF345X05/ownership.xml")
    ),
}


# These are issuer-disclosed reference values, only for ex-post diagnostics.
# A pre-close, opening auction or accounting valuation is not a fill price.
_SHARE_REFERENCES = {
    "LO-201506": (
        72.15,
        "2015-06-11",
        "PRIOR_CLOSE",
        _sec("1424847/000119312515221980/d941804d8k.htm"),
    ),
    "RAI-201707": (
        69.25,
        "2017-07-24",
        "PRIOR_CLOSE",
        _sec("1275283/000095015717001116/xslF345X05/form4.xml"),
    ),
    "BCR-201712": (
        214.32,
        "2017-12-29",
        "ACQUISITION_DATE_CLOSE",
        _sec("10795/000001079518000018/bdx0331201810-q.htm"),
    ),
    "ESRX-201812": (
        179.80,
        "2018-12-20",
        "ACQUISITION_DATE_CLOSE",
        _sec("1739940/000104746919000792/R37.htm"),
    ),
    "RTN": (
        51.0,
        "2020-04-03",
        "OPEN",
        _sec("101829/000010182921000008/rtx-20201231.htm"),
    ),
}


def _valuation(ticker: str, terms: Entitlement) -> dict:
    value, quote, basis, date, url = None, None, "NOT_ESTIMATED", None, None
    if ticker in _SHARE_REFERENCES:
        quote, date, basis, url = _SHARE_REFERENCES[ticker]
        if terms.share_ratio is None:
            raise ValueError("missing conversion ratio for successor quote")
        value = quote * terms.share_ratio
        if terms.cash_usd is not None:
            value += terms.cash_usd
    elif ticker == "FLIR":
        value, basis, date = 57.40, "ISSUER_APPROXIMATION_PRIOR_CLOSE", "2021-05-13"
        url = _sec("1094285/000119312521161542/d494339dex991.htm")
    elif not terms.special_terms and terms.successor is None and terms.cash_usd is not None:
        value, basis, date, url = terms.cash_usd, "CONTRACTUAL_CASH", terms.effective, terms.source
    return {
        "claim_mark_usd": value,
        "successor_quote_usd": quote,
        "valuation_basis": basis,
        "reference_date": date,
        "valuation_url": url,
    }


def event_review(p: Panel) -> list[dict]:
    """Review documentary consideration and residual uncertainty without cash imputation."""
    rows = []
    for symbol, terms in sorted(RIGHTS.items(), key=lambda pair: pair[1].effective):
        if symbol not in p.symbols:
            continue
        j = p.symbols.index(symbol)
        days = np.flatnonzero(p.member[:, j])
        if not days.size or days[-1] + 1 >= len(p.days):
            continue
        exit_i = int(days[-1] + 1)
        marks = days[p.tradable[days, j]]
        last = int(marks[-1]) if marks.size else None
        source = p.metadata["source_codes"][p.source[last, j]] if last is not None else None
        close = float(p.close[last, j]) if last is not None else None
        cash_leg_ratio = mark_ratio = None
        valuation = _valuation(symbol, terms)
        # Contractual cash entitlement divided by the as-traded final quote.
        # No sale or receipt date can be inferred from this ratio.
        if source in {"tiingo", "wiki", "crsp"} and close:
            if terms.cash_usd is not None:
                cash_leg_ratio = terms.cash_usd / close
            if valuation["claim_mark_usd"] is not None:
                mark_ratio = valuation["claim_mark_usd"] / close
        rows.append(
            {
                "symbol": symbol,
                "index_removal": str(p.date_at(exit_i)),
                "last_tradable_member": str(p.date_at(last)) if last is not None else None,
                "source": source,
                "last_source_close": close,
                "cash_leg_to_last_quote": cash_leg_ratio,
                "claim_mark_to_last_quote": mark_ratio,
                **valuation,
                "status": "ENTITLEMENT_ONLY_SETTLEMENT_NOT_VERIFIED",
                "receipt_date": None,
                "realized_proceeds": None,
                **{("terms_url" if k == "source" else k): v for k, v in asdict(terms).items()},
            }
        )
    return rows
