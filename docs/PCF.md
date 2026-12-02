# `olca_contrib.pcf` API

Metered machine energy to PACT v3 product footprints. No openLCA server needed. The plain-language method is in [SUPPLIER_PCF_GUIDE.md](SUPPLIER_PCF_GUIDE.md).

## meter

| Name | What it does |
|---|---|
| `RegisterLog.from_rows(rows)` | `(t seconds, cumulative kWh)` rows; rejects a falling register or a repeated time |
| `RegisterLog.per_second(max_gap_s=5)` | `PerSecondEnergy`; gaps longer than `max_gap_s` are spread evenly and listed in `.catchups` as `(t0, t1, Wh)` |
| `PerSecondEnergy.energy_between(t0, t1)` | kWh in `[t0, t1)`, fractional seconds prorated |
| `TaggedInterval(op_id, unit_id, t0, t1, kind)` | one operation for one part or batch |
| `attribute(per_s, intervals)` | fills `energy_kwh` from the register |
| `check_all(intervals, per_s, rated_kw)` | conservation, overlap, time budget, power bound; empty list means passed |
| `energy_by_unit`, `seconds_by_unit` | totals per part |

## allocation

`allocate_shared(direct_kwh, shared_kwh, rule, seconds=None)` with `rule` in `by_machine_time`, `by_direct_energy`, `equal`, `exclude`. Returns `Allocation` with `total_by_unit`, `excluded_kwh` and `description()`, the text for `allocationRulesDescription`. Negative shared energy raises: it means tagged energy exceeds the meter, so run the checks.

## footprint

- `Fidelity`: `NAMEPLATE < STATISTICAL < MODELED < MEASURED`.
- `Factor(value, per, source=None, low=None, high=None, fidelity=STATISTICAL)`: `source=None` means the company's own factor.
- `Activity(name, amount, unit, factor, primary, fidelity=MEASURED)`: primary activity data cannot be graded below `MODELED`.
- `Footprint(pds_rule="primary_activity")`: `total`, `bounds` (min-max over factor ranges), `primary_data_share` (`primary_activity` or `primary_activity_and_factor`), `secondary_sources`, `weakest_grade`, `shares()`, `measure_next()`, `summary()`.

## pact

- `Product(company_name, company_ids, product_ids, name, description, mass_kg)`.
- `to_pact_v3(fp, product, *, period, boundary, allocation=None, ...)`: a v3.0.3 `ProductFootprint` with declared unit 1 piece, decimal strings, sources listed whenever any factor has one, and an extension (schema `docs/schemas/measured-pcf-0.1.0.json`) carrying bounds, grades and lines.
- `lint_pact_v3(doc)`: list of `Finding(level, field, message)`; `error` for a MUST/SHALL breach, `warning` for a SHOULD or a likely mistake, `info` for a heads-up. Works on any ProductFootprint, not only ones built here.
- `fetch_pact_spec(cache_dir)` and `validate_schema(doc, spec_path)`: the official v3 schema at a pinned commit; needs the `pact` extra (`pip install -e ".[pact]"`).

The PACT specification is not bundled; it is downloaded from the WBCSD repository when you ask for schema validation.
