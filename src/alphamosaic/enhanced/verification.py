"""Read-only checks from exported fills, marks and journals, independent of the simulator.

The adjusted-close verifier does not trust performance output or consult the
production order generator. Raw-action examples use a separate decimal oracle.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import groupby
from math import fsum, isclose, isfinite, prod, sqrt
from pathlib import Path
from typing import Any

import exchange_calendars as xcals
import numpy as np

Row = dict[str, str]
Record = dict[str, Any]
_FORCED = {"REMOVAL", "UNPRICED_LAST", "UNPRICED_ZERO"}
_CASH, _FEE, _SLIP = "$cash_drag", "$commission", "$slippage"


def _read(path: Path, fields: str) -> Iterator[Row]:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh, strict=True)
        header = reader.fieldnames or []
        if not set(fields.split()) <= set(header) or len(header) != len(set(header)):
            raise ValueError(f"{path.name}: missing or duplicate columns")
        previous = ""
        for line, row in enumerate(reader, 2):
            if None in row or None in row.values() or not row["date"] or row["date"] < previous:
                raise ValueError(f"{path.name}:{line}: malformed or unordered ledger")
            previous = row["date"]
            yield row


def _groups(path: Path, fields: str) -> Iterator[tuple[str, list[Row]]]:
    for day, group in groupby(_read(path, fields), key=lambda row: row["date"]):
        yield day, list(group)


def _finite(row: Row, key: str) -> float:
    n = float(row[key])
    if not isfinite(n):
        raise ValueError(f"{row['date']}: nonfinite {key}")
    return n


def _equal(day: str, label: str, observed: float, expected: float, tol: float = 1e-7) -> None:
    if not isclose(observed, expected, abs_tol=tol, rel_tol=2e-11):
        raise ValueError(f"{day} {label}: observed {observed:.16g}, expected {expected:.16g}")


def _decompose(
    ledger: list[dict[str, float]],
    nav: np.ndarray,
    returns: np.ndarray,
    reference: np.ndarray,
    initial: float,
) -> Record:
    """Link daily active P&L at benchmark returns. TE is an Euler decomposition."""
    if len(reference) < 2:
        raise ValueError("need at least two active returns")
    wealth = np.cumprod(1.0 + reference)
    link = wealth[-1] / wealth
    active = returns - reference
    te = float(np.std(active, ddof=1) * sqrt(252))
    denominator = np.r_[initial, nav[:-1]]
    covariance = (active - active.mean()) * (252 / (len(active) - 1))
    dollars: defaultdict[str, float] = defaultdict(float)
    marginal: defaultdict[str, float] = defaultdict(float)
    for i, values in enumerate(ledger):
        for symbol, value in values.items():
            dollars[symbol] += value * link[i]
            marginal[symbol] += value / denominator[i] * covariance[i]
    delta = float(nav[-1] - initial * wealth[-1])
    residual = delta - fsum(dollars.values())
    _equal("terminal", "active dollars", residual, 0, 1e-5)
    split_te = {key: float(value / te) if te > 1e-14 else None for key, value in marginal.items()}
    residual_te = te - fsum(x for x in split_te.values() if x is not None)
    _equal("terminal", "tracking error allocation", residual_te, 0, 1e-9)
    return {
        "active_dollars": delta,
        "tracking_error": te,
        "active_dollars_residual": residual,
        "tracking_error_residual": residual_te,
        "components": [
            {
                "symbol": symbol,
                "active_dollars": float(dollars[symbol]),
                "tracking_error": split_te[symbol],
            }
            for symbol in sorted(dollars, key=lambda key: (-dollars[key], key))
        ],
    }


@dataclass(frozen=True)
class ReferenceMarks:
    """Optional external marks keyed by session, supplied by a separate audit reader."""

    dates: tuple[str, ...]
    prices: Mapping[str, np.ndarray]
    tradable: Mapping[str, np.ndarray]
    members: tuple[frozenset[str], ...] = ()

    def check(self, i: int, symbol: str, price: float, *, fill: bool) -> None:
        day = self.dates[i]
        if symbol not in self.prices:
            raise ValueError(f"{day} {symbol}: no matching price series")
        if fill and not self.tradable[symbol][i]:
            raise ValueError(f"{day} {symbol}: trade on a blocked date")
        _equal(day, symbol + " external close", price, float(self.prices[symbol][i]), 1e-9)


def verify_directory(
    directory: Path,
    *,
    initial_cash: float = 100_000.0,
    fee_bp: float = 10.0,
    slippage_bp: float = 5.0,
    reference: ReferenceMarks | None = None,
) -> Record:
    """Rebuild cash, shares, turnover, net returns and active risk from signed fills.

    The first row is the opening close. Its fees are folded into the first
    return and the passive reference starts with no fee. No cash interest or
    additional dividend credits are allowed on these adjusted units.
    """
    if (
        not all(isfinite(x) and x >= 0 for x in (fee_bp, slippage_bp, initial_cash))
        or not initial_cash
    ):
        raise ValueError("invalid initial cash or friction")
    files = [directory / name for name in ("daily.csv", "trades.csv.gz", "positions.csv.gz")]
    pnl_file = directory / "pnl.csv.gz"
    if pnl_file.exists():
        files.append(pnl_file)
    hashes = {}
    for path in files:
        if path.resolve().parent != directory.resolve():
            raise ValueError("journal must be inside the run")
        with path.open("rb") as fh:
            hashes[path.name] = hashlib.file_digest(fh, "sha256").hexdigest()
    daily = list(_read(files[0], "date nav cash return spy_return turnover commission slippage"))
    fills = _groups(files[1], "date signal_date symbol quantity price commission slippage reason")
    positions = _groups(files[2], "date symbol quantity price")
    dates = tuple(row["date"] for row in daily)
    if len(dates) < 3:
        raise ValueError("opening plus two sessions required")
    calendar = xcals.get_calendar("XNYS")
    expected = calendar.sessions_in_range(dates[0], dates[-1])
    if tuple(expected.strftime("%Y-%m-%d")) != dates:
        raise ValueError("missing or duplicate XNYS session in daily ledger")
    if reference is not None and reference.dates != dates:
        raise ValueError("misaligned independent marks")
    benchmarks = ["SPY", "SPTR"] if "sptr_return" in daily[0] else ["SPY"]
    book: dict[str, float] = {}
    old_values: dict[str, float] = {}
    cash = nav = initial_cash
    navs, returns = [], []
    fees = slips = turnover = max_nav_error = max_cash_error = 0.0
    n_trades = n_positions = 0
    uncertain = []
    active: dict[str, list[dict[str, float]]] = {b: [] for b in benchmarks}
    passive: dict[str, list[float]] = {b: [] for b in benchmarks}
    income: defaultdict[str, float] = defaultdict(float)
    drag: defaultdict[str, float] = defaultdict(float)
    first_costs = (0.0, 0.0)
    previous = calendar.previous_session(dates[0]).strftime("%Y-%m-%d")
    fday, orders = next(fills, ("", []))
    pday, holdings = next(positions, ("", []))
    for i, row in enumerate(daily):
        day = dates[i]
        traded: defaultdict[str, float] = defaultdict(float)
        commissions, slippage, absolute = [], [], []
        executed: dict[str, float] = {}
        if day == fday:
            for order in orders:
                symbol = order["symbol"]
                why = order["reason"]
                if (
                    (why not in _FORCED and why != "REBALANCE")
                    or not symbol
                    or symbol.startswith("$")
                    or symbol in executed
                ):
                    raise ValueError(f"{day}: invalid instrument or reason")
                if order["signal_date"] != (day if why in _FORCED else previous):
                    raise ValueError(f"{day} {symbol}: signal timing mismatch")
                q, price = _finite(order, "quantity"), _finite(order, "price")
                if not q or price < 0 or (price == 0) != (why == "UNPRICED_ZERO"):
                    raise ValueError(f"{day} {symbol}: invalid trade price or size")
                if why in _FORCED and q >= 0:
                    raise ValueError(f"{day} {symbol}: forced exit must be a sale")
                if reference is not None and reference.members:
                    eligible = symbol == "SPY" or symbol in reference.members[i]
                    if why == "REMOVAL" and eligible:
                        raise ValueError(f"{day} {symbol}: removal while still eligible")
                    if why.startswith("UNPRICED_") and reference.tradable[symbol][i]:
                        raise ValueError(f"{day} {symbol}: write-off despite tradable quote")
                if why.startswith("UNPRICED_"):
                    uncertain.append({"date": day, "symbol": symbol, "assumption": why})
                    if why == "UNPRICED_LAST":
                        _equal(day, "prior claim", -q * price, old_values.get(symbol, 0))
                elif reference is not None:
                    reference.check(i, symbol, price, fill=True)
                gross = q * price
                fee = abs(gross) * fee_bp / 10_000
                slip = abs(gross) * slippage_bp / 10_000
                _equal(day, "fill commission", _finite(order, "commission"), fee, 1e-9)
                _equal(day, "fill slippage", _finite(order, "slippage"), slip, 1e-9)
                commissions.append(fee)
                slippage.append(slip)
                drag[symbol] += fee + slip
                absolute.append(abs(gross))
                cash = fsum((cash, -gross, -fee, -slip))
                book[symbol] = book.get(symbol, 0.0) + q
                if cash < -1e-6 or book[symbol] < -1e-8:
                    raise ValueError(f"{day} {symbol}: negative intraday cash or shares")
                if why in _FORCED:
                    _equal(day, "exit quantity", book[symbol], 0, 1e-8)
                traded[symbol] += gross
                executed[symbol] = price
                n_trades += 1
            fday, orders = next(fills, ("", []))
        values: dict[str, float] = {}
        if day == pday:
            for holding in holdings:
                symbol = holding["symbol"]
                q, price = _finite(holding, "quantity"), _finite(holding, "price")
                if symbol in values or not symbol or q <= 0 or price <= 0 or symbol not in book:
                    raise ValueError(f"{day} {symbol}: invalid or duplicate closing position")
                _equal(day, "quantity", q, book[symbol], 1e-8)
                if symbol in executed:
                    _equal(day, "same close mark", price, executed[symbol], 1e-9)
                if reference is not None:
                    if reference.members and symbol != "SPY" and symbol not in reference.members[i]:
                        raise ValueError(f"{day} {symbol}: held after removal")
                    reference.check(i, symbol, price, fill=False)
                values[symbol] = book[symbol] * price
                n_positions += 1
            pday, holdings = next(positions, ("", []))
        for symbol in book.keys() - values.keys():
            _equal(day, f"omitted {symbol} shares", book.pop(symbol), 0, 1e-8)
        post = cash + fsum(values.values())
        if post <= 0 or not isfinite(post):
            raise ValueError(f"{day}: nonpositive NAV")
        if "largest_active" in row:
            maximum = max((v for s, v in values.items() if s != "SPY"), default=0.0)
            _equal(day, "largest active", _finite(row, "largest_active"), maximum / post, 1e-10)
        max_nav_error = max(max_nav_error, abs(post - _finite(row, "nav")))
        max_cash_error = max(max_cash_error, abs(cash - _finite(row, "cash")))
        commission, slip = fsum(commissions), fsum(slippage)
        turn = fsum(absolute) / (post + commission + slip)
        fees += commission
        slips += slip
        turnover += turn
        for key, amount in (
            ("cash", cash),
            ("nav", post),
            ("commission", commission),
            ("slippage", slip),
            ("turnover", turn),
            ("return", post / nav - 1),
        ):
            _equal(
                day,
                key,
                _finite(row, key),
                amount,
                1e-10 if key in ("return", "turnover") else 1e-6,
            )
        gross_pnl = {
            s: fsum((values.get(s, 0), -old_values.get(s, 0), -traded.get(s, 0)))
            for s in sorted(values.keys() | old_values.keys() | traded.keys())
        }
        for symbol, pnl in gross_pnl.items():
            income[symbol] += pnl
        _equal(day, "gross price P&L", post - nav + commission + slip, fsum(gross_pnl.values()))
        if not i:
            first_costs = (commission, slip)
        for name in benchmarks:
            b = _finite(row, name.lower() + "_return")
            if b <= -1 or (i == 0 and b != 0):
                raise ValueError(f"{day}: invalid passive return")
            if not i:
                continue
            if reference is not None:
                index = reference.prices[name]
                _equal(day, name, b, float(index[i] / index[i - 1] - 1), 1e-10)
            start = initial_cash if i == 1 else nav
            parts = {s: pnl - old_values.get(s, 0) * b for s, pnl in gross_pnl.items()}
            parts[_CASH] = -(start - fsum(old_values.values())) * b
            parts[_FEE] = -commission - (first_costs[0] if i == 1 else 0)
            parts[_SLIP] = -slip - (first_costs[1] if i == 1 else 0)
            _equal(day, "active P&L", fsum(parts.values()), post - start * (1 + b))
            active[name].append(parts)
            passive[name].append(b)
        if i:
            navs.append(post)
            returns.append(post / (initial_cash if i == 1 else nav) - 1)
        old_values, nav, previous = values, post, day
    if fday or pday:
        raise ValueError("transaction or holdings outside the daily journal")
    peak = initial_cash
    drawdown = 0.0
    for value in navs:
        peak = max(peak, value)
        drawdown = min(drawdown, value / peak - 1)
    _equal("terminal", "compound wealth", initial_cash * prod(1 + x for x in returns), nav)
    _equal("terminal", "components", fsum(income.values()) - fees - slips, nav - initial_cash, 1e-5)
    net = {s: value - drag[s] for s, value in income.items()}
    if pnl_file in files:
        seen = set()
        with gzip.open(pnl_file, "rt", encoding="utf-8-sig", newline="") as stream:
            for logged in csv.DictReader(stream, strict=True):
                name = logged["symbol"]
                if not name or name in seen:
                    raise ValueError("duplicate P&L record")
                seen.add(name)
                _equal(
                    "terminal", name + " net P&L", float(logged["net_dollars"]), net.get(name, 0.0)
                )
        if net.keys() - seen:
            raise ValueError("missing P&L record")
    return {
        "check": "PASS",
        "scope": "ADJUSTED_CLOSE_ACCOUNTING",
        "marks": "INDEPENDENT_ARCHIVE" if reference is not None else "EXPORTED_JOURNAL_ONLY",
        "sha256": hashes,
        "opening": dates[0],
        "start": dates[1],
        "end": dates[-1],
        "sessions": len(returns),
        "trades": n_trades,
        "position_rows": n_positions,
        "unpriced_exits": uncertain,
        "initial_cash": initial_cash,
        "ending_nav": nav,
        "max_nav_error": max_nav_error,
        "max_cash_error": max_cash_error,
        "turnover": turnover,
        "commission": fees,
        "slippage": slips,
        "cagr": (nav / initial_cash) ** (252 / len(returns)) - 1,
        "max_drawdown": drawdown,
        "gross_pnl_usd": dict(sorted(income.items(), key=lambda kv: (-kv[1], kv[0]))),
        "net_pnl_usd": dict(sorted(net.items(), key=lambda kv: (-kv[1], kv[0]))),
        "attribution": {
            b: _decompose(
                active[b], np.array(navs), np.array(returns), np.array(passive[b]), initial_cash
            )
            for b in benchmarks
        },
        "windows": [
            {
                "start": dates[first + 1],
                "end": dates[first + 63],
                "return": navs[first + 62] / (navs[first - 1] if first else initial_cash) - 1,
                **{b: prod(1 + x for x in p[first : first + 63]) - 1 for b, p in passive.items()},
            }
            for first in range(0, len(returns) - 62, 63)
        ],
    }


@dataclass(frozen=True)
class RawDay:
    """Single-stock scheduled actions for a small, hand-checkable RAW fixture."""

    session: date
    open_price: Decimal | None
    close_price: Decimal
    prior_order: int = 0  # Explicit prior-close order in pre-split share units.
    prior_capacity: int | None = None
    split: int = 1
    dividend: Decimal = Decimal(0)
    pay_date: date | None = None
    delisting_cash_per_share: Decimal | None = None


def raw_oracle(
    days: Sequence[RawDay],
    *,
    initial: Decimal = Decimal(1000),
    fee_bp: Decimal = Decimal(0),
    slippage_bp: Decimal = Decimal(0),
) -> list[Record]:
    """Decimal accounting for the raw-open test cases only, with no signal model."""
    cash, shares = initial, 0
    if not days or initial <= 0 or min(fee_bp, slippage_bp) < 0 or slippage_bp >= 10000:
        raise ValueError("invalid RAW journal")
    receivables: defaultdict[date, Decimal] = defaultdict(Decimal)
    delisted = False
    out = []
    for i, day in enumerate(days):
        if (i and day.session <= days[i - 1].session) or day.split < 1 or day.close_price < 0:
            raise ValueError("invalid date, split or closing price")
        for payment in list(receivables):
            if payment < day.session:
                cash += receivables.pop(payment)
        shares *= day.split
        if day.dividend:
            if not day.pay_date or day.pay_date < day.session or day.dividend < 0:
                raise ValueError("dividend requires sourced payment terms")
            receivables[day.pay_date] += day.dividend * shares
        ordered = day.prior_order * day.split
        filled, fee, slip = 0, Decimal(0), Decimal(0)
        if day.delisting_cash_per_share is not None:
            if delisted or day.delisting_cash_per_share < 0:
                raise ValueError("invalid delisting")
            cash += shares * day.delisting_cash_per_share
            shares, delisted = 0, True
        elif day.open_price is not None and ordered and not delisted:
            if day.open_price <= 0 or (day.prior_capacity is not None and day.prior_capacity < 0):
                raise ValueError("invalid opening evidence")
            direction = 1 if ordered > 0 else -1
            size = abs(ordered)
            if day.prior_capacity is not None:
                size = min(size, day.prior_capacity * day.split)
            unit_slip = day.open_price * slippage_bp / 10000
            price = day.open_price + direction * unit_slip
            unit_fee = price * fee_bp / 10000
            capacity = int(cash // (price + unit_fee)) if direction > 0 else shares
            filled = direction * min(capacity, size)
            fee, slip = abs(filled) * unit_fee, abs(filled) * unit_slip
            cash -= filled * price + fee
            shares += filled
        claims = sum(receivables.values(), Decimal(0))
        out.append(
            {
                "session": day.session.isoformat(),
                "cash": cash,
                "shares": shares,
                "receivable": claims,
                "nav": cash + claims + shares * day.close_price,
                "quantity": filled,
                "unfilled": ordered - filled,
                "fee": fee,
                "slippage": slip,
            }
        )
    return out
