"""
A product carbon footprint built from activity lines.

Each line is an amount of something (kWh of electricity, kg of aluminum
stock) times an emission factor. The footprint keeps, for every line:

- whether the activity data is primary (measured for this product at this
  site) or secondary,
- the factor, its source and version, and an optional low/high range,
- a fidelity grade on the ladder nameplate < statistical < modeled < measured,
  for the activity and for the factor separately.

From these it derives the numbers a customer asks for (total, primary data
share, secondary factor sources) and two things most PCF requests do not
ask for but should: bounds from the factor ranges, and the weakest grade
on the path. A footprint from a perfectly metered machine still carries
the grade of its grid factor, and the bounds say how much that matters.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum


class Fidelity(IntEnum):
    """How a number was obtained, weakest first."""
    NAMEPLATE = 0     # rated or catalog value, not observed
    STATISTICAL = 1   # an average over other products, sites or years
    MODELED = 2       # predicted for this product from a fitted model
    MEASURED = 3      # observed for this product


@dataclass(frozen=True)
class FactorSource:
    """A secondary data source, as PACT ``EmissionFactorSource``."""
    name: str
    version: str

    def to_pact(self) -> dict:
        return {"name": self.name, "version": self.version}


@dataclass(frozen=True)
class Factor:
    """kg CO2e per unit of activity, with an optional range and its source.

    ``source=None`` means the factor is the company's own (primary) value.
    """
    value: float
    per: str
    source: FactorSource | None = None
    low: float | None = None
    high: float | None = None
    fidelity: Fidelity = Fidelity.STATISTICAL
    note: str = ""

    def __post_init__(self):
        if self.value < 0:
            raise ValueError("emission factors here must be non-negative")
        lo = self.value if self.low is None else self.low
        hi = self.value if self.high is None else self.high
        if not lo <= self.value <= hi:
            raise ValueError(f"factor range [{lo}, {hi}] does not contain {self.value}")

    @property
    def is_primary(self) -> bool:
        return self.source is None

    @property
    def lo(self) -> float:
        return self.value if self.low is None else self.low

    @property
    def hi(self) -> float:
        return self.value if self.high is None else self.high


@dataclass(frozen=True)
class Activity:
    name: str
    amount: float
    unit: str
    factor: Factor
    primary: bool
    fidelity: Fidelity = Fidelity.MEASURED

    def __post_init__(self):
        if self.amount < 0:
            raise ValueError(f"{self.name}: negative amount")
        if self.unit != self.factor.per:
            raise ValueError(f"{self.name}: amount in {self.unit} but factor is "
                             f"per {self.factor.per}")
        if self.primary and self.fidelity < Fidelity.MODELED:
            raise ValueError(f"{self.name}: primary activity data cannot be graded "
                             f"{self.fidelity.name}; it was not observed for this product")

    @property
    def kg(self) -> float:
        return self.amount * self.factor.value

    @property
    def kg_lo(self) -> float:
        return self.amount * self.factor.lo

    @property
    def kg_hi(self) -> float:
        return self.amount * self.factor.hi

    @property
    def grade(self) -> Fidelity:
        return min(self.fidelity, self.factor.fidelity)


PDS_RULES = ("primary_activity", "primary_activity_and_factor")


@dataclass
class Footprint:
    """Cradle-to-gate GHG emissions of one declared unit of a product."""
    activities: list[Activity] = field(default_factory=list)
    pds_rule: str = "primary_activity"

    def add(self, activity: Activity) -> "Footprint":
        self.activities.append(activity)
        return self

    @property
    def total(self) -> float:
        return sum(a.kg for a in self.activities)

    @property
    def bounds(self) -> tuple[float, float]:
        """Lowest and highest total if every factor sat at its range end.

        This is a min-max bound over the stated factor ranges, not a
        confidence interval: it says how far the answer moves on factor
        choice alone.
        """
        return (sum(a.kg_lo for a in self.activities),
                sum(a.kg_hi for a in self.activities))

    def _counts_as_primary(self, a: Activity) -> bool:
        if self.pds_rule not in PDS_RULES:
            raise ValueError(f"unknown pds_rule {self.pds_rule!r}; use one of {PDS_RULES}")
        if self.pds_rule == "primary_activity":
            return a.primary
        return a.primary and a.factor.is_primary

    @property
    def primary_data_share(self) -> float:
        """Percent of the total that comes from primary data, under ``pds_rule``."""
        t = self.total
        if t <= 0:
            return 0.0
        return 100.0 * sum(a.kg for a in self.activities if self._counts_as_primary(a)) / t

    @property
    def secondary_sources(self) -> list[FactorSource]:
        seen, out = set(), []
        for a in self.activities:
            s = a.factor.source
            if s is not None and s not in seen:
                seen.add(s)
                out.append(s)
        return out

    @property
    def weakest_grade(self) -> Fidelity:
        if not self.activities:
            raise ValueError("empty footprint")
        return min(a.grade for a in self.activities)

    def shares(self) -> list[tuple[str, float]]:
        t = self.total
        return [(a.name, 100.0 * a.kg / t if t else 0.0) for a in self.activities]

    def measure_next(self) -> list[tuple[str, float, float]]:
        """Lines ranked by how much better data would narrow the bounds.

        Returns ``(name, share of total %, share of bound width %)``. A line
        with a wide factor range and a large share is where the next
        measurement or supplier-specific factor pays off most.
        """
        lo, hi = self.bounds
        width = hi - lo
        t = self.total
        rows = []
        for a in self.activities:
            w = a.kg_hi - a.kg_lo
            rows.append((a.name, 100.0 * a.kg / t if t else 0.0,
                         100.0 * w / width if width else 0.0))
        return sorted(rows, key=lambda r: (-r[2], -r[1]))

    def summary(self) -> str:
        lo, hi = self.bounds
        lines = [f"Total {self.total:.4f} kg CO2e  (bounds {lo:.4f} to {hi:.4f})",
                 f"Primary data share {self.primary_data_share:.1f}% ({self.pds_rule})",
                 f"Weakest grade on the path: {self.weakest_grade.name.lower()}"]
        for a in self.activities:
            src = "own" if a.factor.source is None else f"{a.factor.source.name} {a.factor.source.version}"
            lines.append(f"  {a.name:<28} {a.amount:>10.4f} {a.unit:<4} x {a.factor.value:<8g}"
                         f" = {a.kg:>8.4f} kg  [{'primary' if a.primary else 'secondary'} activity,"
                         f" factor: {src}]")
        return "\n".join(lines)
