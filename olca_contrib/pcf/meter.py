"""
Metered machine energy: from an energy register log to energy per unit.

A cumulative energy register (a kWh counter read by a logger) is the
ground truth. Everything this module produces is a view of it: energy per
operation, energy per serialized unit, and idle energy. The checks here
exist because an attribution table that is not reconciled with the
register can count the same idle seconds twice and still look plausible.

Typical flow::

    log = RegisterLog.from_rows(rows)            # (t_seconds, kwh) pairs
    per_s = log.per_second(max_gap_s=5)          # catch-up steps spread out
    ops = attribute(per_s, operations)           # energy per tagged interval
    problems = check_all(ops, per_s, rated_kw=13.4)
    units = energy_by_unit(ops)
    idle = per_s.total_kwh - sum(op.energy_kwh for op in ops)

No pandas needed; plain lists and dicts throughout.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Reading:
    """One register reading: seconds since any fixed origin, cumulative kWh."""
    t: float
    kwh: float


@dataclass
class PerSecondEnergy:
    """Energy in each whole second from ``start`` to ``start + len(wh)``.

    ``wh[i]`` is the energy (Wh) drawn in second ``[start + i, start + i + 1)``.
    ``catchups`` lists the log gaps whose register increment was spread
    across the gap, as ``(t_start, t_end, wh)``.
    """
    start: int
    wh: list[float]
    catchups: list[tuple[float, float, float]] = field(default_factory=list)

    @property
    def end(self) -> int:
        return self.start + len(self.wh)

    @property
    def total_kwh(self) -> float:
        return sum(self.wh) / 1000.0

    def energy_between(self, t0: float, t1: float) -> float:
        """Energy (kWh) in ``[t0, t1)``, with fractional seconds prorated."""
        if t1 <= t0:
            return 0.0
        t0 = max(t0, self.start)
        t1 = min(t1, self.end)
        if t1 <= t0:
            return 0.0
        total = 0.0
        i0, i1 = int(math.floor(t0)), int(math.ceil(t1))
        for s in range(i0, i1):
            lo, hi = max(t0, s), min(t1, s + 1)
            if hi > lo:
                total += self.wh[s - self.start] * (hi - lo)
        return total / 1000.0


class RegisterLog:
    """A cumulative energy register sampled at irregular times.

    The register only rises. A reading that goes down is a counter reset or
    a logging error and raises, because silently differencing across it
    would invent or erase energy.
    """

    def __init__(self, readings: list[Reading]):
        if len(readings) < 2:
            raise ValueError("need at least two register readings")
        readings = sorted(readings, key=lambda r: r.t)
        for a, b in zip(readings, readings[1:]):
            if b.t == a.t:
                raise ValueError(f"duplicate timestamp {a.t}")
            if b.kwh < a.kwh - 1e-12:
                raise ValueError(
                    f"register fell from {a.kwh} to {b.kwh} kWh between "
                    f"t={a.t} and t={b.t}; counter reset or bad reading")
        self.readings = readings

    @classmethod
    def from_rows(cls, rows) -> "RegisterLog":
        return cls([Reading(float(t), float(k)) for t, k in rows])

    @property
    def metered_kwh(self) -> float:
        """Register rise over the whole log. Every derived total must fit in it."""
        return self.readings[-1].kwh - self.readings[0].kwh

    def gaps(self, max_gap_s: float) -> list[tuple[float, float, float]]:
        """Log gaps longer than ``max_gap_s``, as ``(t0, t1, wh)``."""
        out = []
        for a, b in zip(self.readings, self.readings[1:]):
            if b.t - a.t > max_gap_s:
                out.append((a.t, b.t, (b.kwh - a.kwh) * 1000.0))
        return out

    def per_second(self, max_gap_s: float = 5.0) -> PerSecondEnergy:
        """Spread every register increment evenly over the interval it covers.

        For ordinary one-second sampling this is the plain difference. Across
        a gap longer than ``max_gap_s`` the logger missed readings and the
        register catches up in one step; assigning that whole step to the
        second after the gap would put minutes of energy on one operation.
        Spreading it evenly over the gap is the simplest choice that
        conserves energy. The gaps are reported so a caller can see how much
        energy depends on that choice.
        """
        t_first = int(math.floor(self.readings[0].t))
        t_last = int(math.ceil(self.readings[-1].t))
        wh = [0.0] * (t_last - t_first)
        catchups = []
        for a, b in zip(self.readings, self.readings[1:]):
            inc = (b.kwh - a.kwh) * 1000.0
            span = b.t - a.t
            if span > max_gap_s:
                catchups.append((a.t, b.t, inc))
            rate = inc / span
            s = int(math.floor(a.t))
            while s < b.t:
                lo, hi = max(a.t, s), min(b.t, s + 1)
                if hi > lo:
                    wh[s - t_first] += rate * (hi - lo)
                s += 1
        return PerSecondEnergy(start=t_first, wh=wh, catchups=catchups)


@dataclass
class TaggedInterval:
    """A time interval tagged with an operation and the unit it belongs to.

    ``unit_id`` is the serialized part (or batch) the work was for.
    """
    op_id: str
    unit_id: str
    t0: float
    t1: float
    kind: str = ""
    energy_kwh: float = 0.0

    @property
    def seconds(self) -> float:
        return self.t1 - self.t0

    @property
    def mean_kw(self) -> float:
        return self.energy_kwh * 3600.0 / self.seconds if self.seconds > 0 else 0.0


def attribute(per_s: PerSecondEnergy, intervals: list[TaggedInterval]) -> list[TaggedInterval]:
    """Fill ``energy_kwh`` of each interval from the per-second register energy.

    Energy comes from the register, never from a power model, so the sum over
    non-overlapping intervals cannot exceed the metered rise.
    """
    out = []
    for iv in intervals:
        out.append(TaggedInterval(iv.op_id, iv.unit_id, iv.t0, iv.t1, iv.kind,
                                  per_s.energy_between(iv.t0, iv.t1)))
    return out


@dataclass(frozen=True)
class Violation:
    check: str
    key: str
    detail: str


def check_conservation(attributed_kwh: float, metered_kwh: float,
                       key: str = "log", tol: float = 0.02) -> list[Violation]:
    """Attributed energy must not exceed what the register says was used."""
    if attributed_kwh > metered_kwh * (1 + tol) + 1e-9:
        return [Violation("conservation", key,
                          f"attributed {attributed_kwh:.4f} kWh > metered "
                          f"{metered_kwh:.4f} kWh (+{tol:.0%} tolerance)")]
    return []


def check_time_budget(intervals: list[TaggedInterval], span_s: float | None = None,
                      key: str = "log") -> list[Violation]:
    """Tagged intervals on one machine must not overlap or exceed the log span."""
    out = []
    ivs = sorted(intervals, key=lambda i: i.t0)
    for a, b in zip(ivs, ivs[1:]):
        if b.t0 < a.t1 - 1e-9:
            out.append(Violation("overlap", f"{a.op_id}|{b.op_id}",
                                 f"{a.op_id} ends at {a.t1}, {b.op_id} starts at {b.t0}"))
    if span_s is not None:
        busy = sum(i.seconds for i in ivs)
        if busy > span_s + 1e-9:
            out.append(Violation("time_budget", key,
                                 f"{busy:.0f} s tagged in a {span_s:.0f} s log"))
    return out


def check_power_bound(intervals: list[TaggedInterval], rated_kw: float) -> list[Violation]:
    """Mean power of each interval must lie in [0, rated machine power]."""
    out = []
    for i in intervals:
        if i.energy_kwh < 0 or i.mean_kw > rated_kw * (1 + 1e-9):
            out.append(Violation("power_bound", i.op_id,
                                 f"mean {i.mean_kw:.2f} kW outside [0, {rated_kw}] kW"))
    return out


def check_all(intervals: list[TaggedInterval], per_s: PerSecondEnergy,
              rated_kw: float | None = None, tol: float = 0.02) -> list[Violation]:
    """Run every invariant on one machine's log. Empty list means it passed."""
    v = check_conservation(sum(i.energy_kwh for i in intervals), per_s.total_kwh, tol=tol)
    v += check_time_budget(intervals, span_s=len(per_s.wh))
    if rated_kw is not None:
        v += check_power_bound(intervals, rated_kw)
    return v


def energy_by_unit(intervals: list[TaggedInterval]) -> dict[str, float]:
    """Direct (tagged) energy per unit, kWh."""
    out: dict[str, float] = {}
    for i in intervals:
        out[i.unit_id] = out.get(i.unit_id, 0.0) + i.energy_kwh
    return out


def seconds_by_unit(intervals: list[TaggedInterval]) -> dict[str, float]:
    out: dict[str, float] = {}
    for i in intervals:
        out[i.unit_id] = out.get(i.unit_id, 0.0) + i.seconds
    return out
