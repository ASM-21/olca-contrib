"""Tests for olca_contrib.pcf: metered energy -> PACT v3 product footprints.

None of these need an openLCA server. The guide-figure test recomputes every
number docs/SUPPLIER_PCF_GUIDE.md quotes, so the guide cannot drift from code.
"""

import copy
import json
import os
import re
import unittest
from pathlib import Path

from olca_contrib.pcf import (
    Activity, Factor, FactorSource, Fidelity, Footprint, Product, RegisterLog,
    TaggedInterval, allocate_shared, attribute, check_all, check_power_bound,
    check_time_budget, errors, lint_pact_v3, to_pact_v3,
)
from olca_contrib.pcf import example
from olca_contrib.pcf.pact import dec

ROOT = Path(__file__).resolve().parents[1]
SRC = FactorSource("Test factors", "1")


def _fp(rule="primary_activity"):
    fp = Footprint(pds_rule=rule)
    fp.add(Activity("electricity", 2.0, "kWh",
                    Factor(0.5, "kWh", source=SRC, low=0.25, high=1.0), primary=True))
    fp.add(Activity("steel", 1.0, "kg",
                    Factor(2.0, "kg", source=None, fidelity=Fidelity.MEASURED), primary=True))
    fp.add(Activity("freight", 10.0, "tkm",
                    Factor(0.1, "tkm", source=SRC, fidelity=Fidelity.NAMEPLATE),
                    primary=False, fidelity=Fidelity.STATISTICAL))
    return fp


class TestRegisterLog(unittest.TestCase):

    def test_rejects_falling_register(self):
        with self.assertRaises(ValueError):
            RegisterLog.from_rows([(0, 1.0), (1, 0.9)])

    def test_rejects_duplicate_time(self):
        with self.assertRaises(ValueError):
            RegisterLog.from_rows([(0, 1.0), (0, 1.1)])

    def test_per_second_conserves_register_rise(self):
        log = RegisterLog.from_rows(example.register_rows())
        ps = log.per_second(max_gap_s=5)
        self.assertAlmostEqual(ps.total_kwh, log.metered_kwh, places=9)

    def test_gap_is_spread_not_dumped(self):
        log = RegisterLog.from_rows([(0, 0.0), (1, 0.001), (11, 0.011)])
        ps = log.per_second(max_gap_s=5)
        self.assertEqual(len(ps.catchups), 1)
        t0, t1, wh = ps.catchups[0]
        self.assertEqual((t0, t1), (1, 11))
        self.assertAlmostEqual(wh, 10.0)
        for w in ps.wh[1:11]:
            self.assertAlmostEqual(w, 1.0)

    def test_energy_between_prorates(self):
        log = RegisterLog.from_rows([(0, 0.0), (1, 0.001), (2, 0.003)])
        ps = log.per_second()
        self.assertAlmostEqual(ps.energy_between(0.5, 1.5), 0.0015)
        self.assertEqual(ps.energy_between(2, 1), 0.0)
        self.assertAlmostEqual(ps.energy_between(-10, 10), 0.003)


class TestChecks(unittest.TestCase):

    def setUp(self):
        self.r = example.run()

    def test_example_passes_every_check(self):
        self.assertEqual(self.r["violations"], [])

    def test_overlap_is_caught(self):
        ivs = [TaggedInterval("a", "u", 0, 10), TaggedInterval("b", "u", 5, 15)]
        v = check_time_budget(ivs)
        self.assertEqual([x.check for x in v], ["overlap"])

    def test_time_budget_is_caught(self):
        ivs = [TaggedInterval("a", "u", 0, 10)]
        self.assertEqual([x.check for x in check_time_budget(ivs, span_s=5)], ["time_budget"])

    def test_double_tagging_breaks_conservation(self):
        ps = self.r["per_second"]
        twice = attribute(ps, [TaggedInterval("all", "u", ps.start, ps.end),
                               TaggedInterval("all-again", "u", ps.start, ps.end)])
        checks = {v.check for v in check_all(twice, ps)}
        self.assertIn("conservation", checks)
        self.assertIn("overlap", checks)

    def test_naive_catchup_breaks_power_bound(self):
        # Booking a 20 s gap's increment into one second implies a power the
        # machine cannot draw. The spread version stays under the rating.
        ps = self.r["per_second"]
        t0, t1, wh = ps.catchups[0]
        naive = TaggedInterval("naive", "SN-003", t1 - 1, t1, energy_kwh=wh / 1000.0)
        v = check_power_bound([naive], example.RATED_KW)
        self.assertEqual([x.check for x in v], ["power_bound"])
        self.assertAlmostEqual(naive.mean_kw, wh * 3.6)
        spread = attribute(ps, [TaggedInterval("spread", "SN-003", t0, t1)])
        self.assertEqual(check_power_bound(spread, example.RATED_KW), [])


class TestAllocation(unittest.TestCase):

    DIRECT = {"A": 1.0, "B": 3.0}
    SECONDS = {"A": 300.0, "B": 100.0}

    def test_every_rule_conserves_energy(self):
        for rule in ("by_machine_time", "by_direct_energy", "equal"):
            a = allocate_shared(self.DIRECT, 2.0, rule, self.SECONDS)
            self.assertAlmostEqual(sum(a.total_by_unit.values()), 6.0, msg=rule)
            self.assertAlmostEqual(a.excluded_kwh, 0.0, msg=rule)

    def test_rules_split_as_named(self):
        t = allocate_shared(self.DIRECT, 2.0, "by_machine_time", self.SECONDS)
        self.assertAlmostEqual(t.shared_by_unit["A"], 1.5)
        e = allocate_shared(self.DIRECT, 2.0, "by_direct_energy")
        self.assertAlmostEqual(e.shared_by_unit["B"], 1.5)
        q = allocate_shared(self.DIRECT, 2.0, "equal")
        self.assertAlmostEqual(q.shared_by_unit["A"], 1.0)

    def test_exclude_reports_what_was_left_out(self):
        a = allocate_shared(self.DIRECT, 2.0, "exclude")
        self.assertAlmostEqual(a.excluded_kwh, 2.0)
        self.assertIn("exclud", a.description().lower())

    def test_errors(self):
        with self.assertRaises(ValueError):
            allocate_shared(self.DIRECT, -0.1, "equal")
        with self.assertRaises(ValueError):
            allocate_shared(self.DIRECT, 1.0, "by_weight")
        with self.assertRaises(ValueError):
            allocate_shared(self.DIRECT, 1.0, "by_machine_time")
        with self.assertRaises(ValueError):
            allocate_shared(self.DIRECT, 1.0, "by_machine_time", {"A": 1.0})


class TestFootprint(unittest.TestCase):

    def test_total_and_bounds(self):
        fp = _fp()
        self.assertAlmostEqual(fp.total, 1.0 + 2.0 + 1.0)
        self.assertEqual(fp.bounds, (0.5 + 2.0 + 1.0, 2.0 + 2.0 + 1.0))

    def test_pds_depends_on_rule(self):
        self.assertAlmostEqual(_fp("primary_activity").primary_data_share, 75.0)
        self.assertAlmostEqual(_fp("primary_activity_and_factor").primary_data_share, 50.0)
        with self.assertRaises(ValueError):
            _fp("anything").primary_data_share

    def test_weakest_grade_and_sources(self):
        fp = _fp()
        self.assertEqual(fp.weakest_grade, Fidelity.NAMEPLATE)
        self.assertEqual(fp.secondary_sources, [SRC])

    def test_measure_next_ranks_by_bound_width(self):
        self.assertEqual(_fp().measure_next()[0][0], "electricity")

    def test_validation(self):
        with self.assertRaises(ValueError):
            Factor(-1, "kg")
        with self.assertRaises(ValueError):
            Factor(1, "kg", low=2)
        with self.assertRaises(ValueError):
            Activity("x", 1, "kg", Factor(1, "kWh"), primary=True)
        with self.assertRaises(ValueError):
            Activity("x", 1, "kg", Factor(1, "kg"), primary=True,
                     fidelity=Fidelity.STATISTICAL)
        with self.assertRaises(ValueError):
            Footprint().weakest_grade


class TestPact(unittest.TestCase):

    def setUp(self):
        self.doc = example.run()["pact"]["SN-001"]

    def test_example_has_no_lint_errors(self):
        self.assertEqual(errors(lint_pact_v3(self.doc)), [])

    def test_example_shape(self):
        pcf = self.doc["pcf"]
        self.assertEqual(self.doc["specVersion"], "3.0.3")
        self.assertEqual(pcf["declaredUnitOfMeasurement"], "piece")
        self.assertEqual(pcf["declaredUnitAmount"], "1")
        self.assertEqual(pcf["productMassPerDeclaredUnit"], "0.35")
        self.assertEqual(pcf["pcfExcludingBiogenicUptake"], pcf["pcfIncludingBiogenicUptake"])
        self.assertTrue(pcf["secondaryEmissionFactorSources"])
        self.assertIn("allocat", pcf["allocationRulesDescription"].lower())
        json.dumps(self.doc)

    def test_pds_convention_is_flagged(self):
        fields = {f.field for f in lint_pact_v3(self.doc) if f.level == "warning"}
        self.assertIn("pcf.primaryDataShare", fields)

    def _broken(self, edit):
        d = copy.deepcopy(self.doc)
        edit(d)
        return {f.field for f in errors(lint_pact_v3(d))}

    def test_lint_catches_breaches(self):
        def no_sources(d):
            d["pcf"]["primaryDataShare"] = "40"
            d["pcf"].pop("secondaryEmissionFactorSources")
        cases = {
            "specVersion": lambda d: d.update(specVersion="2.2.0"),
            "productIds": lambda d: d.update(productIds=["bracket-1"]),
            "pcf.pcfExcludingBiogenicUptake":
                lambda d: d["pcf"].update(pcfExcludingBiogenicUptake="1e-3"),
            "pcf.secondaryEmissionFactorSources": no_sources,
            "pcf.declaredUnitOfMeasurement":
                lambda d: d["pcf"].update(declaredUnitOfMeasurement="bracket"),
        }
        for field, edit in cases.items():
            self.assertIn(field, self._broken(edit), msg=field)

    def test_missing_required_fields(self):
        found = {f.field for f in errors(lint_pact_v3({}))}
        self.assertIn("id", found)
        self.assertIn("pcf", found)

    def test_dec_never_uses_exponent(self):
        for x in (1e-9, 1.5e12, 0.1 + 0.2, -0.0, 3):
            self.assertRegex(dec(x), r"^-?\d+(\.\d+)?$", msg=repr(x))

    def test_extension_validates_against_published_schema(self):
        try:
            from jsonschema import Draft202012Validator
        except ImportError:
            self.skipTest("jsonschema not installed")
        schema = json.loads((ROOT / "docs/schemas/measured-pcf-0.1.0.json").read_text())
        ext = self.doc["extensions"][0]
        self.assertEqual(ext["dataSchema"], schema["$id"])
        Draft202012Validator(schema).validate(ext["data"])

    def test_official_schema_when_available(self):
        # Set PACT_SPEC_PATH to the v3 OpenAPI file (olca pcf-lint --fetch-schema
        # downloads it) to run this; CI does.
        path = os.environ.get("PACT_SPEC_PATH")
        if not path:
            self.skipTest("PACT_SPEC_PATH not set")
        from olca_contrib.pcf import validate_schema
        self.assertEqual(validate_schema(self.doc, path), [])

    def test_piece_needs_a_mass(self):
        fp = _fp()
        p = Product("Shop", ["urn:pact:company:customcode:s"],
                    ["urn:pact:product:customcode:p"], "Part", "A part", mass_kg=0)
        found = lint_pact_v3(to_pact_v3(fp, p, period=_period(), boundary="test"))
        self.assertIn("pcf.productMassPerDeclaredUnit", {f.field for f in errors(found)})


def _period():
    import datetime as dt
    return (dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc),
            dt.datetime(2026, 2, 1, tzinfo=dt.timezone.utc))


class TestDocsMatchCode(unittest.TestCase):

    GUIDE = ROOT / "docs" / "SUPPLIER_PCF_GUIDE.md"

    def test_every_guide_figure_is_current(self):
        text = self.GUIDE.read_text(encoding="utf-8")
        for key, value in example.guide_figures().items():
            self.assertIn(value, text, msg=f"{key}: guide does not say {value!r}")

    def test_no_banned_figures(self):
        # No doc may scale a background database factor by a multiplier.
        pat = re.compile(r"(ecoinvent.{0,60}\b\d+(\.\d+)?\s*[x×]\b)|"
                         r"(\b\d+(\.\d+)?\s*[x×]\b.{0,60}ecoinvent)|"
                         r"ecoinvent\s+multiplier", re.I | re.S)
        for p in list((ROOT / "docs").glob("*.md")) + [ROOT / "README.md"]:
            for m in pat.finditer(p.read_text(encoding="utf-8")):
                self.fail(f"{p.name}: {m.group(0)!r}")


if __name__ == "__main__":
    unittest.main()
