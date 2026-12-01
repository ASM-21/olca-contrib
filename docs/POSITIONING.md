# Where `olca_contrib.pcf` sits

A short note for researchers and practitioners on how the metered-energy PCF path relates to the manufacturing-energy literature and to supply-chain PCF exchange. Every paper cited here was checked for authors, venue and DOI; claims about each are limited to what its abstract says.

## The problem it addresses

Two communities measure the same thing for different readers.

Manufacturing researchers measure machine-tool energy to build unit-process inventories and energy models. Dahmus and Gutowski [1] showed in a system-level analysis of machining that "the energy requirements of actual material removal can be quite small when compared to the total energy associated with machine tool operation". Gutowski, Dahmus and Thiriez [2] found that specific energy requirements "are not constant as many life cycle analysis tools assume", and that process rate is the most important variable for estimating them. Later work on cutting-fluid strategies notes that auxiliary components are the main consumers during the use phase [5].

Supply chains, meanwhile, now ask suppliers for a footprint per product in a fixed exchange format. PACT v3 [6] defines `primaryDataShare` as the "share of primary data in the final absolute PCF value excluding biogenic CO2 uptake" and requires, in prose rather than in its JSON schema, a set of consistency rules a validator alone will not catch.

The research results say a per-part energy number taken from a constant specific-energy factor will be wrong, mostly because of the non-cutting load. The exchange format asks for that per-part number. This module is the bridge: it takes the energy register a shop already has and produces the per-part number with its assumptions written into the fields the customer reads.

## Relation to prior methods

**CO2PE! / UPLCI.** Kellens et al. [3, 4] proposed a methodology for unit-process life-cycle inventory with a screening approach and an in-depth approach. The in-depth approach has four modules: a time study, a power consumption study, a consumables study and an emissions study. Tagged operation intervals plus a cumulative register are the time study and the power study, run continuously and per part instead of per campaign. The output differs: CO2PE! produces unit-process datasets for LCI databases, while this produces product-specific footprints for a named customer.

**Empirical energy models.** Kara and Li [7] presented an empirical model relating energy to process variables for material removal that predicts consumption "with an accuracy of more than 90%". Where no meter is available, a model of this kind is the next best source, and the fidelity ladder here grades its output `MODELED`, below `MEASURED` and above a statistical average or a nameplate value. The grade travels with the line into the PACT extension, so a receiver can tell a modeled kWh from a metered one.

## What is new here

The pieces are standard. What the module adds is putting them in one checked path and making the choices visible:

1. **Invariants as code.** Conservation against the register, non-overlapping time, and a power bound run on every log. A logger gap is spread rather than dumped into one second, which would otherwise create a physically impossible spike on whichever part was running.
2. **An explicit allocation rule.** Idle and shared energy has to go somewhere. A short search did not turn up a dedicated, agreed method for allocating machine idle energy to individual parts, so the module treats it as a reporting choice: four named rules, one applied consistently, and its text written into `allocationRulesDescription`. This is a gap worth a proper review before anyone claims more.
3. **Bounds and grades next to the point value.** PACT v3 has `dqi` and `uncertaintyAssessmentDescription` but no field for a numeric range. An extension carries min-max bounds over stated factor ranges and the weakest grade on the path, and `measure_next()` says which input to improve first.
4. **A linter for prose-only rules.** Decimal-string encoding, the biogenic identity, declared-unit and mass rules, and listing secondary sources whenever the primary data share is under 100%.

## Open questions

- **Primary data share for measured amounts with secondary factors.** Programs read this differently. The module computes both conventions and asks the reporter to say which was used; a systematic comparison of program rules would settle what should be the default.
- **Idle-energy allocation.** Machine-time, direct-energy, equal and exclusion rules give different answers when idle share is large. Which one best reflects causation for batch versus one-off work is an empirical question that metered shop data could answer.
- **Auxiliary loads on separate circuits.** Coolant, compressed air and chip handling may sit on other meters. Cutting-fluid supply alone has been reported as a large share of total energy in some studies cited in [5], so boundary text must say whether they are in.
- **Bounds versus uncertainty.** Min-max bounds over factor ranges are honest but wide. A move to distributions needs factor uncertainty data that most published factor sets do not yet give per entry.

## References

1. Dahmus, J. B., and Gutowski, T. G. (2004). An environmental analysis of machining. ASME International Mechanical Engineering Congress and Exposition. doi:10.1115/IMECE2004-62600
2. Gutowski, T., Dahmus, J., and Thiriez, A. (2006). Electrical energy requirements for manufacturing processes. 13th CIRP International Conference on Life Cycle Engineering, Leuven.
3. Kellens, K., Dewulf, W., Overcash, M., Hauschild, M. Z., and Duflou, J. R. (2012). Methodology for systematic analysis and improvement of manufacturing unit process life-cycle inventory (UPLCI), CO2PE! initiative. Part 1: Methodology description. International Journal of Life Cycle Assessment 17, 69-78. doi:10.1007/s11367-011-0340-4
4. Kellens, K., Dewulf, W., Overcash, M., Hauschild, M. Z., and Duflou, J. R. (2012). Part 2: Case studies. International Journal of Life Cycle Assessment 17, 242-251. doi:10.1007/s11367-011-0352-0
5. Madanchi, N., Thiede, S., Gutowski, T. G., and Herrmann, C. (2019). Modeling the impact of cutting fluid strategies on environmentally conscious machining systems. Procedia CIRP 80, 150-155. doi:10.1016/j.procir.2019.01.068
6. WBCSD Partnership for Carbon Transparency. Technical Specifications for PCF Data Exchange, version 3.0.3. https://github.com/wbcsd/data-exchange-protocol
7. Kara, S., and Li, W. (2011). Unit process energy consumption models for material removal processes. CIRP Annals 60(1), 37-40. doi:10.1016/j.cirp.2011.03.018
