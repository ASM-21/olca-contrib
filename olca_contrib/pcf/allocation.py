"""
Allocating shared machine energy (idle, warm-up, standby) to units.

Tagged energy belongs to a unit by measurement. Energy drawn while the
machine waited between parts belongs to no unit by measurement, and any
split of it is a choice. This module makes the choice explicit, applies
it, and writes the sentence that goes into PACT's
``allocationRulesDescription`` so the receiver can see it.

Rules:

``"by_machine_time"``  in proportion to each unit's tagged seconds
``"by_direct_energy"`` in proportion to each unit's tagged energy
``"equal"``            the same amount to every unit
``"exclude"``          nobody; the shared energy is left out and reported
                       as exempted, so the PCF is honest about the cut
"""

from __future__ import annotations

from dataclasses import dataclass

RULES = ("by_machine_time", "by_direct_energy", "equal", "exclude")


@dataclass
class Allocation:
    rule: str
    shared_kwh: float
    direct_kwh: dict[str, float]
    shared_by_unit: dict[str, float]

    @property
    def total_by_unit(self) -> dict[str, float]:
        return {u: self.direct_kwh[u] + self.shared_by_unit.get(u, 0.0)
                for u in self.direct_kwh}

    @property
    def excluded_kwh(self) -> float:
        return self.shared_kwh if self.rule == "exclude" else 0.0

    def description(self) -> str:
        """Text for PACT ``allocationRulesDescription``."""
        n = len(self.direct_kwh)
        base = (f"Machine electricity is metered by a cumulative energy register. "
                f"Energy drawn while a unit's operations ran is assigned to that unit "
                f"directly ({n} units). ")
        shared = f"{self.shared_kwh:.4f} kWh of shared energy (idle, standby, between parts) "
        if self.rule == "exclude":
            return base + shared + "is excluded and counted in exemptedEmissionsPercent."
        how = {
            "by_machine_time": "in proportion to each unit's tagged machine time",
            "by_direct_energy": "in proportion to each unit's directly metered energy",
            "equal": "equally to each unit",
        }[self.rule]
        return base + shared + f"is allocated {how}."


def allocate_shared(direct_kwh: dict[str, float], shared_kwh: float, rule: str,
                    seconds: dict[str, float] | None = None) -> Allocation:
    """Split ``shared_kwh`` across units by ``rule``. Totals are conserved."""
    if rule not in RULES:
        raise ValueError(f"unknown rule {rule!r}; use one of {RULES}")
    if shared_kwh < -1e-12:
        raise ValueError(f"shared energy is negative ({shared_kwh} kWh): the tagged "
                         "energy exceeds the metered total; run the meter checks")
    shared_kwh = max(shared_kwh, 0.0)
    units = list(direct_kwh)
    if not units:
        raise ValueError("no units to allocate to")
    if rule == "exclude":
        return Allocation(rule, shared_kwh, dict(direct_kwh), {u: 0.0 for u in units})
    if rule == "equal":
        weights = {u: 1.0 for u in units}
    elif rule == "by_direct_energy":
        weights = dict(direct_kwh)
    else:
        if seconds is None:
            raise ValueError("rule 'by_machine_time' needs seconds per unit")
        missing = set(units) - set(seconds)
        if missing:
            raise ValueError(f"no machine time for units {sorted(missing)}")
        weights = {u: seconds[u] for u in units}
    total_w = sum(weights.values())
    if total_w <= 0:
        raise ValueError(f"weights for rule {rule!r} sum to zero")
    shared = {u: shared_kwh * weights[u] / total_w for u in units}
    return Allocation(rule, shared_kwh, dict(direct_kwh), shared)
