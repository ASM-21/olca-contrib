"""
A worked example: three machined parts, one energy register, one PCF each.

Everything here is synthetic. The machine, the times and both emission
factors are made up and labelled as such, so the numbers show how the
method works and must not be quoted as a footprint of anything real.
``docs/SUPPLIER_PCF_GUIDE.md`` walks through this example, and a test
recomputes every number the guide quotes.
"""

from __future__ import annotations

import datetime as dt

from olca_contrib.pcf.allocation import allocate_shared
from olca_contrib.pcf.footprint import Activity, Factor, FactorSource, Fidelity, Footprint
from olca_contrib.pcf.meter import (
    RegisterLog, TaggedInterval, attribute, check_all, energy_by_unit, seconds_by_unit,
)
from olca_contrib.pcf.pact import Product, to_pact_v3

ILLUSTRATIVE = FactorSource("Illustrative factors, not for reporting", "0")
GRID = Factor(0.40, "kWh", source=ILLUSTRATIVE, low=0.30, high=0.70,
              fidelity=Fidelity.STATISTICAL,
              note="annual-average grid factor; range covers a choice of year and method")
ALUMINUM = Factor(8.0, "kg", source=ILLUSTRATIVE, low=1.0, high=16.0,
                  fidelity=Fidelity.STATISTICAL,
                  note="range spans high-recycled-content to primary ingot")
RATED_KW = 15.0
IDLE_KW = 0.5
STOCK_KG = 1.20
PART_KG = 0.35

# (unit, operation, kind, start s, end s, power kW while running)
SCHEDULE = [
    ("SN-001", "SN-001/rough",  "roughing",   60,  360, 4.0),
    ("SN-001", "SN-001/finish", "finishing", 380,  560, 2.5),
    ("SN-002", "SN-002/rough",  "roughing",  700, 1030, 4.0),
    ("SN-002", "SN-002/finish", "finishing", 1050, 1230, 2.5),
    ("SN-003", "SN-003/rough",  "roughing",  1400, 1700, 4.0),
    ("SN-003", "SN-003/finish", "finishing", 1720, 1900, 2.5),
]
LOG_END = 2000
LOG_GAP = (1500, 1520)   # the logger missed 20 s in the middle of SN-003 roughing


def power_at(t: float) -> float:
    for _u, _o, _k, t0, t1, kw in SCHEDULE:
        if t0 <= t < t1:
            return kw
    return IDLE_KW


def register_rows() -> list[tuple[float, float]]:
    """Cumulative kWh once a second, with one 20 s gap."""
    rows, kwh = [], 0.0
    for t in range(0, LOG_END + 1):
        if t > 0:
            kwh += power_at(t - 1) / 3600.0
        if LOG_GAP[0] < t < LOG_GAP[1]:
            continue
        rows.append((float(t), kwh))
    return rows


def run(allocation_rule: str = "by_machine_time") -> dict:
    """Run the pipeline end to end and return every intermediate result."""
    log = RegisterLog.from_rows(register_rows())
    per_s = log.per_second(max_gap_s=5)
    tagged = attribute(per_s, [TaggedInterval(op, u, t0, t1, kind)
                               for u, op, kind, t0, t1, _kw in SCHEDULE])
    violations = check_all(tagged, per_s, rated_kw=RATED_KW)
    direct = energy_by_unit(tagged)
    shared = per_s.total_kwh - sum(direct.values())
    alloc = allocate_shared(direct, shared, allocation_rule, seconds_by_unit(tagged))
    footprints, docs = {}, {}
    period = (dt.datetime(2026, 1, 5, 7, 0, tzinfo=dt.timezone.utc),
              dt.datetime(2026, 1, 5, 8, 0, tzinfo=dt.timezone.utc))
    for unit, kwh in alloc.total_by_unit.items():
        fp = Footprint()
        fp.add(Activity("machine electricity", kwh, "kWh", GRID, primary=True,
                        fidelity=Fidelity.MEASURED))
        fp.add(Activity("aluminum bar stock", STOCK_KG, "kg", ALUMINUM, primary=True,
                        fidelity=Fidelity.MEASURED))
        footprints[unit] = fp
        product = Product(
            company_name="Example Machine Shop (synthetic)",
            company_ids=["urn:pact:company:customcode:example-shop"],
            product_ids=[f"urn:pact:product:customcode:bracket-{unit.lower()}"],
            name="Machined bracket",
            description="6061 aluminum bracket, milled from bar stock (synthetic example)",
            mass_kg=PART_KG)
        docs[unit] = to_pact_v3(
            fp, product, period=period, allocation=alloc,
            boundary=("Cradle to gate: aluminum bar stock and machine electricity. "
                      "Coolant, tooling, compressed air and transport are outside the boundary."),
            comment=("Synthetic example from olca-contrib; factors are illustrative. "
                     "Primary data share counts lines whose activity amount was measured "
                     "for this product, whatever the factor source (primary_activity)."),
            created=period[1], pf_id=f"00000000-0000-4000-8000-00000000000{unit[-1]}")
    return {"log": log, "per_second": per_s, "tagged": tagged, "violations": violations,
            "direct": direct, "shared_kwh": shared, "allocation": alloc,
            "footprints": footprints, "pact": docs}


def guide_figures() -> dict[str, str]:
    """Every number docs/SUPPLIER_PCF_GUIDE.md quotes, formatted as it appears there.

    tests/test_pcf.py checks that each string is in the guide, so the guide
    cannot drift from the code.
    """
    r = run()
    ps = r["per_second"]
    fp = r["footprints"]["SN-001"]
    lo, hi = fp.bounds
    shares = dict(fp.shares())
    nxt = {name: width for name, _share, width in fp.measure_next()}
    excl = run("exclude")["footprints"]["SN-001"].total
    gap_wh = ps.catchups[0][2]
    return {
        "metered_kwh": f"{ps.total_kwh:.3f} kWh",
        "shared_kwh": f"{r['shared_kwh']:.3f} kWh",
        "shared_pct": f"{100 * r['shared_kwh'] / ps.total_kwh:.1f}%",
        "gap": f"{gap_wh:.1f} Wh",
        "gap_naive_kw": f"{gap_wh * 3.6:.0f} kW",
        "rated_kw": f"{RATED_KW:.0f} kW",
        "sn001_kwh": f"{r['allocation'].total_by_unit['SN-001']:.3f} kWh",
        "sn001_total": f"{fp.total:.2f} kg CO2e",
        "sn001_bounds": f"{lo:.2f} to {hi:.2f} kg CO2e",
        "aluminum_share": f"{shares['aluminum bar stock']:.0f}%",
        "electricity_share": f"{shares['machine electricity']:.0f}%",
        "aluminum_width": f"{nxt['aluminum bar stock']:.0f}%",
        "exclude_total": f"{excl:.2f} kg CO2e",
    }
