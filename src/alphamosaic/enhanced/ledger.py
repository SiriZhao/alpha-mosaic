"""Continuous, cash-funded close reconstruction. Units are total-return units, never live shares."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from alphamosaic.enhanced.allocation import Allocator
from alphamosaic.enhanced.archive import Panel


@dataclass(frozen=True)
class Costs:
    total_bp: float = 15.0
    fee_bp: float = 10.0
    initial: float = 100000.0
    integer: bool = False
    zero_recovery: bool = False
    capacity: bool = False
    interest: float = 0.0

    def __post_init__(self) -> None:
        if not 0 <= self.fee_bp <= self.total_bp <= 1000 or not (
            np.isfinite(self.initial) and self.initial > 0 and 0 <= self.interest <= 0.1
        ):
            raise ValueError("Invalid cost or capital assumption")


@dataclass
class Replay:
    daily: pd.DataFrame
    summary: dict[str, Any]
    equity: np.ndarray

    @property
    def returns(self) -> np.ndarray:
        return self.equity[1:] / np.r_[1.0, self.equity[1:-1]] - 1


def _write(frame: pd.DataFrame, path: Path) -> None:
    frame.to_csv(
        path,
        index=False,
        compression={"method": "gzip", "compresslevel": 2, "mtime": 0}
        if path.suffix == ".gz"
        else None,
    )


def _execution(
    current: np.ndarray,
    desired: np.ndarray,
    units: np.ndarray,
    nav: float,
    can_trade: np.ndarray,
    cost: Costs,
    adv: np.ndarray | None,
    lots: np.ndarray | None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Fixed-point budget after cost, then sell first. Do not redistribute failed orders."""
    if (desired < 0).any() or not np.isfinite(desired).all() or desired.sum() > 1 + 1e-9:
        raise ValueError("Invalid target")
    locked = np.where(can_trade, 0, current)
    wanted = np.where(can_trade, desired, 0)
    amount = float(wanted.sum())
    fixed = float(locked.sum())
    available = nav
    for _ in range(48):
        scale = min(available, max(0.0, available - fixed) / amount) if amount else 0.0
        target = locked + scale * wanted
        if lots is not None:
            # Never increase order size on data gaps. Raw provider share equivalence only.
            integral = np.floor(target / np.where(lots > 0, lots, 1.0)) * lots
            target = np.where(can_trade & (lots > 0), integral, np.where(can_trade, 0.0, locked))
        trade = target - current
        if adv is not None:
            trade = np.clip(trade, -0.001 * adv, 0.001 * adv)
            rate = (cost.total_bp + 100 * np.sqrt(abs(trade) / np.where(adv > 0, adv, 1.0))) / 10000
        else:
            rate = cost.total_bp / 10000
        drag = abs(trade) * rate
        post = nav - float(drag.sum())
        if abs(post - available) <= 1e-10 or (lots is not None and post >= available):
            break
        available = post
    else:
        raise ArithmeticError("Cash equation did not converge")
    short = float((current + trade).sum() - post)
    if short > 1e-8:
        buys = np.maximum(trade, 0.0)
        if short > buys.sum() + 1e-7:
            raise ArithmeticError("Unfunded sale or capacity constraint")
        trade -= buys * min(1.0, short / float(buys.sum()))
        if lots is not None:
            trade = np.where(
                (trade > 0) & (lots > 0),
                np.floor(trade / np.where(lots > 0, lots, 1)) * lots,
                trade,
            )
        if adv is not None:
            rate = (cost.total_bp + 100 * np.sqrt(abs(trade) / np.where(adv > 0, adv, 1.0))) / 10000
        drag = abs(trade) * rate
    change = np.divide(trade, units, out=np.zeros_like(trade), where=units > 0)
    fee = abs(trade) * (cost.fee_bp / 10000)
    return change, fee, drag - fee


class Market:
    def __init__(
        self,
        panel: Panel,
        first: int,
        last: int,
        benchmark: np.ndarray,
        book: dict[int, pd.DataFrame],
        progress: Callable[[str], None],
    ):
        self.panel, self.first, self.last = panel, first, last
        self.names = [*panel.symbols, "SPY"]
        self.lookup = {s: j for j, s in enumerate(self.names)}
        self.days = [str(panel.date_at(i)) for i in range(len(panel.days))]
        self.marks = np.column_stack([panel.prices, panel.spy])
        self.active = np.column_stack([panel.member, np.ones(len(panel.days), bool)])
        self.trade = np.column_stack([panel.tradable, np.isfinite(panel.spy) & (panel.spy > 0)])
        self.book = book
        self.benchmark = benchmark
        self.progress = progress
        if (
            len(benchmark) != last - first + 1
            or not (np.isfinite(benchmark) & (benchmark > 0)).all()
        ):
            raise ValueError("Incomplete benchmark interval")

    def run(
        self,
        rule: Allocator,
        cost: Costs,
        phase: int = 0,
        folder: Path | None = None,
        cancel: Callable[[], None] | None = None,
    ) -> Replay:
        if phase not in (0, 7, 14):
            raise ValueError("Invalid phase")
        panel = self.panel
        count = len(self.names)
        cash = prev = cost.initial
        units = np.zeros(count)
        contribution = np.zeros(count)
        daily = []
        trades = []
        positions = []
        orders = []
        misses = []
        assumptions = []
        targets: dict[str, float] | None = None
        first = self.first - 1
        exits = 0
        max_weight = 0.0
        max_count = 0
        signals = []
        tax = cost.fee_bp / 10000
        slip = (cost.total_bp - cost.fee_bp) / 10000
        for t in range(first, self.last):
            if cancel and (t - first) % 126 == 0:
                cancel()
            date = self.days[t]
            if t > first:
                cash *= (1 + cost.interest) ** (1 / 252)
            held = units > 0
            removed = held & ~self.active[t]
            exits += int(removed.sum())
            marks = self.marks[t]
            unknown = held & (~np.isfinite(marks) | (removed & ~self.trade[t]))
            px = np.where(np.isfinite(marks), marks, 0.0)
            if unknown.any():
                px[unknown] = 0 if cost.zero_recovery else self.marks[t - 1, unknown]
                for j in np.flatnonzero(unknown):
                    assumptions.append(
                        {
                            "date": date,
                            "symbol": self.names[j],
                            "last_value": float(units[j] * self.marks[t - 1, j]),
                            "removed": bool(removed[j]),
                        }
                    )
            value = units * px
            if held.any():
                contribution[held] += units[held] * (px[held] - self.marks[t - 1, held])
            nav = float(cash + value.sum())
            if not np.isfinite(nav) or nav <= 0:
                raise ValueError("Invalid NAV")
            turnover = commission = slippage = 0.0
            if (
                (t - first - phase) % rule.interval == 0
                and t >= first + phase
                and (rule.name != "SPY_BUY" or t == first + phase)
            ):
                # Weights use the PRIOR close. t marks only determine dollar settlement.
                prior = {
                    self.names[j]: float(units[j] * self.marks[t - 1, j] / prev)
                    for j in np.flatnonzero(held)
                }
                targets = rule.decide(panel, t - 1, self.book[t - 1], prior)
                if folder:
                    for s, w in targets.items():
                        signals.append((self.days[t - 1], date, s, w))
            else:
                targets = None
            if targets is not None or removed.any() or unknown.any():
                forced = removed | unknown
                wanted = np.zeros(count)
                if targets is not None:
                    for s, w in targets.items():
                        j = self.lookup[s]
                        if self.trade[t, j] and self.active[t, j] and px[j] > 0:
                            wanted[j] = w
                        else:
                            misses.append((date, s, "INELIGIBLE_OR_HALTED", w))
                allowed = (
                    (self.trade[t] & self.active[t])
                    if targets is not None
                    else np.zeros(count, bool)
                )
                locked = held & ~allowed & ~forced
                if targets is not None:
                    for j in np.flatnonzero(locked):
                        misses.append((date, self.names[j], "LOCKED", None))
                idx = np.flatnonzero(held | (wanted > 0))
                local = forced[idx]
                adv = None
                if cost.capacity:
                    dv = np.r_[
                        np.median(panel.dollar_volume[t - 60 : t], axis=0),
                        np.median(panel.spy_dollar_volume[t - 60 : t]),
                    ]
                    adv = np.where(np.isfinite(dv[idx]) & (dv[idx] > 0), dv[idx], 0.0)
                    adv[local] = np.maximum(adv[local], value[idx][local] * 1001)
                lots = None
                if cost.integer:
                    raw = np.r_[panel.close[t], panel.spy_close[t]][idx]
                    if not (np.isfinite(raw[~local]) & (raw[~local] > 0)).all():
                        raise ValueError("Missing provider close for integer sensitivity")
                    lots = np.where(local, 1.0, raw)
                changes, fees, slips = _execution(
                    value[idx], wanted[idx], px[idx], nav, allowed[idx] | local, cost, adv, lots
                )
                changes[local] = -units[idx[local]]
                # Zero-recovery is a write-off, not a zero-price market trade.
                if adv is None:
                    fees[local] = value[idx[local]] * tax
                    slips[local] = value[idx[local]] * slip
                if adv is not None:
                    for k in np.flatnonzero(
                        (abs(changes * px[idx]) >= adv * 0.001 - 1e-9) & ~local
                    ):
                        misses.append((date, self.names[idx[k]], "CAPACITY_LIMIT", float(adv[k])))
                for k in np.argsort(changes, kind="stable"):
                    j = idx[k]
                    qty = float(changes[k])
                    if abs(qty) < 1e-14:
                        continue
                    if abs(qty + units[j]) < 1e-11:
                        qty = -float(units[j])
                    principal = qty * px[j]
                    fees_k = abs(principal) * tax
                    impact = (
                        100 * np.sqrt(abs(principal) / adv[k]) / 10000
                        if adv is not None and adv[k] > 0
                        else 0.0
                    )
                    slips_k = abs(principal) * (slip + impact)
                    if abs(fees[k] - fees_k) > 1e-7 or abs(slips[k] - slips_k) > 1e-7:
                        raise ArithmeticError("Execution and settled costs disagree")
                    cash -= principal + fees_k + slips_k
                    units[j] += qty
                    if cash < -1e-6 or units[j] < -1e-10:
                        raise ArithmeticError("Negative cash or short position")
                    contribution[j] -= fees_k + slips_k
                    turnover += abs(principal) / nav
                    commission += fees_k
                    slippage += slips_k
                    if folder:
                        reason = (
                            ("UNPRICED_ZERO" if cost.zero_recovery else "UNPRICED_LAST")
                            if unknown[j]
                            else ("REMOVAL" if removed[j] else "REBALANCE")
                        )
                        trades.append(
                            (
                                date,
                                date if forced[j] else self.days[t - 1],
                                self.names[j],
                                qty,
                                px[j],
                                fees_k,
                                slips_k,
                                reason,
                            )
                        )
                if -1e-7 < cash < 0:
                    cash = 0.0
                if folder:
                    orders.append((date, nav, float(value.sum()), cash, turnover))
            value = units * px
            after = cash + float(value.sum())
            if (
                abs(after - (nav - commission - slippage)) > 1e-6
                or not np.isfinite(after)
                or after <= 0
            ):
                raise ArithmeticError("Settlement identity failed")
            mark = float(value[:-1].max(initial=0.0) / after)
            max_weight = max(max_weight, mark)
            max_count = max(max_count, int((units[:-1] > 0).sum()))
            if folder:
                positions.extend(
                    (date, self.names[j], units[j], px[j]) for j in np.flatnonzero(units > 0)
                )
            spy = panel.spy[t] / panel.spy[t - 1] - 1 if t > first else 0.0
            ref = (
                self.benchmark[t - first] / self.benchmark[t - first - 1] - 1 if t > first else 0.0
            )
            daily.append(
                (
                    date,
                    after,
                    cash,
                    after / prev - 1,
                    spy,
                    ref,
                    turnover,
                    commission,
                    slippage,
                    mark,
                )
            )
            prev = after
        data = pd.DataFrame(
            daily,
            columns=pd.Index(
                [
                    "date",
                    "nav",
                    "cash",
                    "return",
                    "spy_return",
                    "sptr_return",
                    "turnover",
                    "commission",
                    "slippage",
                    "largest_active",
                ]
            ),
        )
        ranked = sorted(
            (
                (self.names[j], float(x))
                for j, x in enumerate(contribution)
                if j < count - 1 and x != 0
            ),
            key=lambda a: (-a[1], a[0]),
        )
        summary = {
            "unpriced_exits": len(assumptions),
            "assumptions": assumptions,
            "forced_exits": exits,  # Legacy field: removals only, may overlap unpriced exits.
            "member_removals": exits,
            "involuntary_exits": exits + sum(not a["removed"] for a in assumptions),
            "unfilled": len(misses),
            "top": dict(ranked[:10]),
            "bottom": dict(ranked[-10:]),
            "spy_pnl": float(contribution[-1]),
            "stock_pnl": float(contribution[:-1].sum()),
            "cash_interest_or_residual": float(prev - cost.initial - contribution.sum()),
            "peak_active_weight_including_drift": max_weight,
            "max_positions": max_count,
            "turnover": float(data.turnover.sum()),
            "commission": float(data.commission.sum()),
            "slippage": float(data.slippage.sum()),
            "ending_nav": float(prev),
        }
        if folder:
            folder.mkdir(parents=True, exist_ok=False)
            _write(data, folder / "daily.csv")
            for filename, values, headers in [
                (
                    "trades",
                    trades,
                    "date signal_date symbol quantity price commission slippage reason",
                ),
                ("positions", positions, "date symbol quantity price"),
                ("orders", orders, "date pre_nav pre_invested post_cash turnover"),
                ("targets", signals, "signal_date date symbol target"),
                ("misses", misses, "date symbol reason target_or_capacity"),
                ("pnl", list(zip(self.names, contribution, strict=True)), "symbol net_dollars"),
            ]:
                _write(pd.DataFrame(values, columns=headers.split()), folder / f"{filename}.csv.gz")
        return Replay(data, summary, data.nav.to_numpy() / cost.initial)
