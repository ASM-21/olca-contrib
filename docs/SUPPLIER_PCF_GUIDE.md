# Answering a customer's product carbon footprint request from metered machine data

This guide is for machine shops and other parts suppliers whose customers have started asking for a product carbon footprint (PCF) per part, usually in the WBCSD PACT format (formerly Pathfinder). It shows how to build one from the electricity your own machines actually used, what to write down so the number survives a customer's review, and where the number is weakest.

It walks through one synthetic example that ships with this package (`olca_contrib.pcf.example`). The machine, times and emission factors are made up and labelled "Illustrative factors, not for reporting", so copy the method, not the numbers. A test recomputes every figure quoted below, so the guide and the code cannot drift apart.

## What the customer is asking for

A PACT v3 `ProductFootprint` is one JSON document per product. The fields that cause most back-and-forth are:

- `declaredUnitOfMeasurement` and `declaredUnitAmount`: for a discrete part, declare 1 `piece` and give the part mass in `productMassPerDeclaredUnit`.
- `pcfExcludingBiogenicUptake`: the footprint itself, kg CO2e per declared unit.
- `primaryDataShare`: the spec defines it as the "share of primary data in the final absolute PCF value excluding biogenic CO2 uptake".
- `secondaryEmissionFactorSources`: every database or published factor you used.
- `allocationRulesDescription` and `boundaryProcessesDescription`: how you split shared energy, and what you left out.

## 1. Meter energy, not power

Log the cumulative energy register (kWh) of each machine's meter, ideally once a second. Do not integrate a power reading or multiply nameplate power by run time: the register is the one number the utility bill and your own meter agree on, and everything downstream is checked against it.

In the example the machine runs three brackets (SN-001 to SN-003) in a little over half an hour, and the register rises by 1.482 kWh.

Loggers drop readings. When one does, the register keeps counting, so the next reading carries all the energy of the gap. In the example the logger misses 20 seconds in the middle of SN-003 roughing, and the next reading jumps by 22.2 Wh. `RegisterLog.per_second()` spreads that increment evenly across the gap. Booking it into the single second after the gap would imply a mean draw of 80 kW on a machine rated at 15 kW, which is how a logging glitch turns into a fake energy spike on one part.

## 2. Tag work to parts

Take start and stop times for each operation from the machine controller or MES and tag each interval with the serial number or batch it was for. `attribute()` fills each interval's energy from the per-second register, so tagged energy can never exceed what the meter saw.

## 3. Run the checks before you trust a number

`check_all()` runs three invariants on each machine's log:

- conservation: energy tagged to operations does not exceed the register rise;
- time budget: tagged intervals do not overlap and do not exceed the log span;
- power bound: no interval's mean power is outside 0 to the machine rating.

An empty list means the log passed. Tagging the same span twice, a clock offset between the controller and the meter, or a dumped catch-up step each break one of these. The example passes all three.

## 4. Decide what to do with shared energy, and write it down

Energy drawn between tagged operations (idle, warm-up, waiting on the operator) belongs to no single part. In the example that is 0.074 kWh, or 5.0% of the metered total. On real machines the share is often larger, because pumps, coolant, fans and controls run whether or not the spindle is cutting.

`allocate_shared()` offers four rules: `by_machine_time`, `by_direct_energy`, `equal`, and `exclude`. Pick one, apply it to every product, and paste `Allocation.description()` into `allocationRulesDescription`. With `by_machine_time`, SN-001 carries 0.482 kWh. If you choose `exclude`, the shared energy is reported as left out rather than silently dropped.

## 5. Build activity lines and name every factor's source

Each line is an amount times a factor: kWh of machine electricity times a grid factor, kg of bar stock times a material factor. For each line, record whether the activity amount was measured for this product (primary) and where the factor came from. A factor from a database or a published average is secondary data even when the amount it multiplies was metered, so its source goes in `secondaryEmissionFactorSources`.

SN-001 comes to 9.79 kg CO2e: 98% from the aluminum bar stock and 2% from machine electricity.

On `primaryDataShare`, programs differ on whether a line with a measured amount and a secondary factor counts as primary. `Footprint` supports both readings (`pds_rule="primary_activity"` or `"primary_activity_and_factor"`). Say which you used in `comment`; the linter warns when a footprint reports 100% while listing secondary sources, because that is exactly where reviewers disagree.

## 6. Report how far the number could move

Give each factor a low and high value that covers the honest range of choices (grid year and method, recycled versus primary metal). `Footprint.bounds` sums the ends of those ranges. For SN-001 the result is 1.34 to 19.54 kg CO2e. That is not a confidence interval; it says how much the answer depends on factor choice alone.

`measure_next()` ranks lines by their share of that width. Here the aluminum line accounts for 99% of it, so a mill certificate or a supplier-specific footprint for the bar stock would narrow the answer far more than a better electricity meter would. The allocation rule barely matters for this part: excluding shared energy entirely gives 9.78 kg CO2e. Knowing which input dominates is often the most useful thing to tell the customer.

## 7. Produce the document and lint it

`to_pact_v3()` writes the ProductFootprint with a declared unit of 1 piece, the part mass, the allocation text and an extension that carries the bounds and the grade of every line (schema in `docs/schemas/measured-pcf-0.1.0.json`). `lint_pact_v3()` checks it against the v3 rules, including the ones the JSON schema cannot express: decimal strings, the biogenic identity, declared unit and mass rules, and listing secondary sources whenever the primary data share is under 100%. From the command line:

```
olca pcf-example --out pcf-out
olca pcf-lint pcf-out/SN-001.json --fetch-schema
```

`--fetch-schema` also validates against the official PACT v3 schema, downloaded at a pinned commit.

## What not to claim

- A clean lint is not verification. It means none of these checks fired.
- Metered electricity makes that line primary. It does not make the footprint primary, and it says nothing about material, tooling, coolant or transport.
- The illustrative factors in the example are not for reporting. Use the factors your customer or program requires, with their source and version.
