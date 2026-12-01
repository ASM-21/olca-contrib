"""
Example 4: metered machine energy to PACT v3 product footprints (no server).

Runs the synthetic three-part example from docs/SUPPLIER_PCF_GUIDE.md:
register log -> per-second energy -> tagged operations -> checks ->
shared-energy allocation -> footprint with bounds -> PACT v3 JSON -> lint.

Run:
    python examples/04_metered_to_pact.py
"""

import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from olca_contrib.pcf import errors, lint_pact_v3
from olca_contrib.pcf import example


def main():
    r = example.run()
    ps = r["per_second"]
    print(f"Metered {ps.total_kwh:.4f} kWh over {len(ps.wh)} s")
    for t0, t1, wh in ps.catchups:
        print(f"  log gap {t0:.0f}-{t1:.0f} s: {wh:.1f} Wh spread over {t1 - t0:.0f} s")
    print(f"Checks: {'all passed' if not r['violations'] else r['violations']}")
    print(f"Shared energy {r['shared_kwh']:.4f} kWh")
    print(r["allocation"].description())

    for unit, fp in r["footprints"].items():
        print(f"\n{unit}\n{fp.summary()}")
        top = fp.measure_next()[0]
        print(f"  measure next: {top[0]} ({top[2]:.0f}% of the bound width)")

    doc = r["pact"]["SN-001"]
    findings = lint_pact_v3(doc)
    print("\nLint of SN-001:")
    for f in findings:
        print(f"  {f}")
    assert not errors(findings), "example must lint clean"
    assert not r["violations"], "example must pass the meter checks"
    print("\nSN-001 ProductFootprint (pcf block):")
    print(json.dumps(doc["pcf"], indent=2)[:1200])


if __name__ == "__main__":
    main()
