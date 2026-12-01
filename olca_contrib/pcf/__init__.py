"""
Product carbon footprints from metered machine energy, in PACT v3 format.

    meter       register log -> energy per operation and per unit, with checks
    allocation  shared (idle) energy -> units, with the rule written down
    footprint   activity lines -> total, primary data share, bounds, grades
    pact        Footprint -> PACT v3 ProductFootprint; lint any ProductFootprint

None of this needs an openLCA server. See docs/PCF.md for the API and
docs/SUPPLIER_PCF_GUIDE.md for the method in plain language.
"""

from olca_contrib.pcf.meter import (
    Reading, RegisterLog, PerSecondEnergy, TaggedInterval, Violation,
    attribute, check_all, check_conservation, check_time_budget, check_power_bound,
    energy_by_unit, seconds_by_unit,
)
from olca_contrib.pcf.allocation import Allocation, allocate_shared, RULES
from olca_contrib.pcf.footprint import (
    Activity, Factor, FactorSource, Fidelity, Footprint, PDS_RULES,
)
from olca_contrib.pcf.pact import (
    Product, Finding, to_pact_v3, lint_pact_v3, errors, fetch_pact_spec, validate_schema,
)

__all__ = [
    "Reading", "RegisterLog", "PerSecondEnergy", "TaggedInterval", "Violation",
    "attribute", "check_all", "check_conservation", "check_time_budget",
    "check_power_bound", "energy_by_unit", "seconds_by_unit",
    "Allocation", "allocate_shared", "RULES",
    "Activity", "Factor", "FactorSource", "Fidelity", "Footprint", "PDS_RULES",
    "Product", "Finding", "to_pact_v3", "lint_pact_v3", "errors",
    "fetch_pact_spec", "validate_schema",
]
