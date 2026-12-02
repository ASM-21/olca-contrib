"""
PACT v3 ProductFootprint records: build one from a Footprint, and lint any.

PACT (the WBCSD Partnership for Carbon Transparency, formerly Pathfinder)
is the format large buyers increasingly use to ask suppliers for product
carbon footprints. Its OpenAPI schema checks types and required fields.
Several of its rules are written in prose and a JSON Schema validator
cannot see them, for example:

- ``secondaryEmissionFactorSources`` MUST be present when secondary data
  was used, and MUST be absent when none was,
- ``productMassPerDeclaredUnit`` MUST be 0 for energy, logistics and
  service units and the product mass otherwise,
- ``pcfExcludingBiogenicUptake`` is the sum of the fossil, land and
  removal terms,
- ``packagingGhgEmissions`` MUST be undefined when packaging is excluded.

``lint_pact_v3`` checks those, plus the schema basics, without the schema
file. ``validate_schema`` runs the official schema when you have it; the
spec is not bundled here because its licence does not clearly allow
redistribution, so ``fetch_pact_spec`` downloads it at a pinned commit.
"""

from __future__ import annotations

import datetime as dt
import re
import uuid
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_EVEN

from olca_contrib.pcf.allocation import Allocation
from olca_contrib.pcf.footprint import Footprint

SPEC_VERSION = "3.0.3"
# wbcsd/data-exchange-protocol, spec/v3/openapi.yaml (info.version 3.0.3)
SPEC_COMMIT = "cf4ebedb18d42f3453bcc868e01159321297c09a"
SPEC_URL = ("https://raw.githubusercontent.com/wbcsd/data-exchange-protocol/"
            f"{SPEC_COMMIT}/spec/v3/openapi.yaml")
EXTENSION_SCHEMA = ("https://raw.githubusercontent.com/ASM-21/olca-contrib/main/"
                    "docs/schemas/measured-pcf-0.1.0.json")

DECLARED_UNITS = ("liter", "kilogram", "cubic meter", "kilowatt hour", "megajoule",
                  "ton kilometer", "square meter", "piece", "hour", "megabit second")
MASSLESS_UNITS = ("kilowatt hour", "megajoule", "ton kilometer", "hour", "megabit second")

REQUIRED_PF = ("id", "specVersion", "created", "status", "companyName", "companyIds",
               "productDescription", "productIds", "productNameCompany", "pcf")
REQUIRED_PCF = ("declaredUnitOfMeasurement", "declaredUnitAmount",
                "productMassPerDeclaredUnit", "referencePeriodStart", "referencePeriodEnd",
                "pcfExcludingBiogenicUptake", "pcfIncludingBiogenicUptake",
                "fossilGhgEmissions", "fossilCarbonContent", "ipccCharacterizationFactors",
                "crossSectoralStandards", "exemptedEmissionsPercent")
# Terms of pcfExcludingBiogenicUptake, per the x-comment in the v3 schema.
PCF_EXCL_TERMS = ("fossilGhgEmissions", "landUseChangeGhgEmissions",
                  "landManagementBiogenicCO2Emissions", "landManagementBiogenicCO2Removals",
                  "technologicalCO2Removals", "ccsTechnologicalCO2Capture",
                  "biogenicNonCO2Emissions")
NON_NEGATIVE = ("fossilGhgEmissions", "fossilCarbonContent", "biogenicCarbonContent",
                "recycledCarbonContent", "landUseChangeGhgEmissions", "landCarbonLeakage",
                "landManagementFossilGhgEmissions", "landManagementBiogenicCO2Emissions",
                "biogenicNonCO2Emissions", "landAreaOccupation", "aircraftGhgEmissions",
                "packagingGhgEmissions", "packagingBiogenicCarbonContent",
                "outboundLogisticsGhgEmissions", "ccuCarbonContent")
NON_POSITIVE = ("landManagementBiogenicCO2Removals", "biogenicCO2Uptake",
                "ccsTechnologicalCO2Capture", "technologicalCO2Removals")
DECIMAL_RE = re.compile(r"^[+-]?\d+(\.\d+)?$")
URN_RE = re.compile(r"^urn:[a-z0-9][a-z0-9-]{0,31}:\S+$", re.IGNORECASE)


def dec(x: float, places: int = 6) -> str:
    """A PACT decimal string: plain digits, no exponent, trailing zeros trimmed."""
    d = Decimal(repr(float(x))).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_EVEN)
    s = format(d, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _iso(t: dt.datetime) -> str:
    if t.tzinfo is None:
        raise ValueError("timestamps must be timezone-aware")
    return t.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


@dataclass
class Product:
    """Who made what. IDs must be URNs, e.g. ``urn:pact:company:customcode:ABC``."""
    company_name: str
    company_ids: list[str]
    product_ids: list[str]
    name: str
    description: str
    mass_kg: float


def to_pact_v3(fp: Footprint, product: Product, *,
               period: tuple[dt.datetime, dt.datetime],
               boundary: str,
               allocation: Allocation | None = None,
               exempted_percent: float = 0.0,
               exempted_description: str = "",
               ipcc: tuple[str, ...] = ("AR6",),
               standards: tuple[str, ...] = ("ISO14067",),
               dqi: dict[str, float] | None = None,
               comment: str = "",
               created: dt.datetime | None = None,
               pf_id: str | None = None,
               with_extension: bool = True) -> dict:
    """One ProductFootprint for one piece of ``product``.

    The declared unit is ``piece`` with amount 1, so the PCF is per part and
    ``productMassPerDeclaredUnit`` is the part mass. Every activity line is
    treated as fossil GHG emissions; this builder has no biogenic, land or
    removal terms, and raises nothing for them because it never writes them.
    """
    if not fp.activities:
        raise ValueError("footprint has no activity lines")
    created = created or dt.datetime.now(dt.timezone.utc)
    total = fp.total
    pcf = {
        "declaredUnitOfMeasurement": "piece",
        "declaredUnitAmount": "1",
        "productMassPerDeclaredUnit": dec(product.mass_kg),
        "referencePeriodStart": _iso(period[0]),
        "referencePeriodEnd": _iso(period[1]),
        "pcfExcludingBiogenicUptake": dec(total),
        "pcfIncludingBiogenicUptake": dec(total),
        "fossilGhgEmissions": dec(total),
        "fossilCarbonContent": "0",
        "ipccCharacterizationFactors": list(ipcc),
        "crossSectoralStandards": list(standards),
        "exemptedEmissionsPercent": dec(exempted_percent, 2),
        "boundaryProcessesDescription": boundary,
        "primaryDataShare": dec(fp.primary_data_share, 2),
    }
    if exempted_percent > 0:
        pcf["exemptedEmissionsDescription"] = exempted_description
    if allocation is not None:
        pcf["allocationRulesDescription"] = allocation.description()
    if fp.secondary_sources:
        pcf["secondaryEmissionFactorSources"] = [s.to_pact() for s in fp.secondary_sources]
    if dqi is not None:
        pcf["dqi"] = {k: dec(v, 1) for k, v in dqi.items()}
    doc = {
        "id": pf_id or str(uuid.uuid4()),
        "specVersion": SPEC_VERSION,
        "created": _iso(created),
        "status": "Active",
        "companyName": product.company_name,
        "companyIds": list(product.company_ids),
        "productDescription": product.description,
        "productIds": list(product.product_ids),
        "productNameCompany": product.name,
        "pcf": pcf,
    }
    if comment:
        doc["comment"] = comment
    if with_extension:
        lo, hi = fp.bounds
        doc["extensions"] = [{
            "specVersion": "2.0.0",
            "dataSchema": EXTENSION_SCHEMA,
            "data": {
                "boundsKgCO2e": [dec(lo), dec(hi)],
                "boundsMeaning": "min-max over stated emission factor ranges",
                "weakestGrade": fp.weakest_grade.name.lower(),
                "primaryDataShareRule": fp.pds_rule,
                "lines": [{
                    "name": a.name, "amount": dec(a.amount), "unit": a.unit,
                    "kgCO2e": dec(a.kg),
                    "primaryActivity": a.primary,
                    "activityGrade": a.fidelity.name.lower(),
                    "factorGrade": a.factor.fidelity.name.lower(),
                    "factorSource": (None if a.factor.source is None
                                     else f"{a.factor.source.name} {a.factor.source.version}"),
                } for a in fp.activities],
            },
        }]
    return doc


@dataclass(frozen=True)
class Finding:
    level: str      # "error" breaks a MUST/SHALL; "warning" a SHOULD; "info" a heads-up
    field: str
    message: str

    def __str__(self) -> str:
        return f"{self.level:<7} {self.field}: {self.message}"


def _num(pcf: dict, key: str) -> Decimal | None:
    v = pcf.get(key)
    if v is None or not isinstance(v, str) or not DECIMAL_RE.match(v):
        return None
    return Decimal(v)


def lint_pact_v3(doc: dict) -> list[Finding]:
    """Check a ProductFootprint against PACT v3 rules, including prose-only ones.

    Errors are breaches of MUST/SHALL. Warnings are SHOULDs or likely
    mistakes. An empty list does not certify a PCF; it means none of these
    checks fired.
    """
    out: list[Finding] = []
    E = lambda f, m: out.append(Finding("error", f, m))
    W = lambda f, m: out.append(Finding("warning", f, m))
    I = lambda f, m: out.append(Finding("info", f, m))

    for k in REQUIRED_PF:
        if k not in doc:
            E(k, "required field missing")
    if not str(doc.get("specVersion", "")).startswith("3."):
        E("specVersion", f"{doc.get('specVersion')!r} is not a 3.x version")
    if doc.get("status") not in (None, "Active", "Deprecated"):
        E("status", "must be Active or Deprecated")
    for k in ("companyIds", "productIds"):
        ids = doc.get(k)
        if ids is not None:
            if not isinstance(ids, list) or not ids:
                E(k, "must be a non-empty list")
            else:
                for u in ids:
                    if not isinstance(u, str) or not URN_RE.match(u):
                        E(k, f"{u!r} is not a URN")
    pcf = doc.get("pcf")
    if not isinstance(pcf, dict):
        return out

    for k in REQUIRED_PCF:
        if k not in pcf:
            E(f"pcf.{k}", "required field missing")
    for k, v in pcf.items():
        if (k.endswith(("Emissions", "Uptake", "Content", "Removals", "Capture", "Amount",
                        "Percent", "Share", "Occupation", "Leakage", "DeclaredUnit"))
                and not isinstance(v, (bool, list, dict))):
            if not isinstance(v, str) or not DECIMAL_RE.match(v):
                E(f"pcf.{k}", f"{v!r} is not a decimal string")

    unit = pcf.get("declaredUnitOfMeasurement")
    if unit is not None and unit not in DECLARED_UNITS:
        E("pcf.declaredUnitOfMeasurement", f"{unit!r} not in {DECLARED_UNITS}")
    amount = _num(pcf, "declaredUnitAmount")
    if amount is not None and amount <= 0:
        E("pcf.declaredUnitAmount", "must be greater than zero")
    mass = _num(pcf, "productMassPerDeclaredUnit")
    if mass is not None and unit is not None:
        if unit in MASSLESS_UNITS and mass != 0:
            E("pcf.productMassPerDeclaredUnit", f"SHALL be 0 for declared unit {unit!r}")
        if unit not in MASSLESS_UNITS and mass == 0:
            E("pcf.productMassPerDeclaredUnit", f"MUST be the product mass for {unit!r}")
        if unit == "kilogram" and amount is not None and mass != amount:
            W("pcf.productMassPerDeclaredUnit",
              f"declared unit is {amount} kilogram, so the mass per declared unit "
              f"should be {amount} kg, not {mass}")
    if unit == "kilogram" and amount is not None and amount != 1:
        W("pcf.declaredUnitAmount",
          "with kilogram, PACT expects 1 for bulk products; for a discrete part, "
          "declare 1 piece and give its mass in productMassPerDeclaredUnit")

    for k in NON_NEGATIVE:
        v = _num(pcf, k)
        if v is not None and v < 0:
            E(f"pcf.{k}", "must be zero or positive")
    for k in NON_POSITIVE:
        v = _num(pcf, k)
        if v is not None and v > 0:
            E(f"pcf.{k}", "must be zero or negative (removals and uptake are negative)")

    excl = _num(pcf, "pcfExcludingBiogenicUptake")
    incl = _num(pcf, "pcfIncludingBiogenicUptake")
    terms = [_num(pcf, k) for k in PCF_EXCL_TERMS]
    if excl is not None and terms[0] is not None:
        s = sum(t for t in terms if t is not None)
        if abs(s - excl) > max(Decimal("1e-6"), abs(excl) * Decimal("1e-6")):
            E("pcf.pcfExcludingBiogenicUptake",
              f"{excl} but its terms ({', '.join(k for k, t in zip(PCF_EXCL_TERMS, terms) if t is not None)}) sum to {s}")
    if excl is not None and incl is not None:
        uptake = _num(pcf, "biogenicCO2Uptake") or Decimal(0)
        if abs(excl + uptake - incl) > max(Decimal("1e-6"), abs(excl) * Decimal("1e-6")):
            E("pcf.pcfIncludingBiogenicUptake",
              f"{incl} but excluding-uptake {excl} plus biogenicCO2Uptake {uptake} is {excl + uptake}")

    start, end = pcf.get("referencePeriodStart"), pcf.get("referencePeriodEnd")
    try:
        if start and end:
            t0 = dt.datetime.fromisoformat(start.replace("Z", "+00:00"))
            t1 = dt.datetime.fromisoformat(end.replace("Z", "+00:00"))
            if t1 <= t0:
                E("pcf.referencePeriodEnd", "must be after referencePeriodStart")
    except ValueError:
        E("pcf.referencePeriod", "start or end is not an ISO 8601 date-time")

    ipcc = pcf.get("ipccCharacterizationFactors")
    if isinstance(ipcc, list):
        if not ipcc or any(not re.match(r"^AR\d+$", str(x)) for x in ipcc):
            E("pcf.ipccCharacterizationFactors", "must be non-empty, each like 'AR6'")
        elif "AR6" not in ipcc:
            W("pcf.ipccCharacterizationFactors", "the methodology asks for the latest, AR6")
    std = pcf.get("crossSectoralStandards")
    if isinstance(std, list) and not std:
        E("pcf.crossSectoralStandards", "must be non-empty")

    pds = _num(pcf, "primaryDataShare")
    sources = pcf.get("secondaryEmissionFactorSources")
    if pds is None:
        if "primaryDataShare" not in pcf:
            E("pcf.primaryDataShare", "SHALL be reported")
    else:
        if not 0 <= pds <= 100:
            E("pcf.primaryDataShare", "must be a percent between 0 and 100")
        if pds < 100 and not sources:
            E("pcf.secondaryEmissionFactorSources",
              "primary data share is below 100%, so secondary data was used and its "
              "sources MUST be listed")
        if pds == 100 and sources:
            W("pcf.primaryDataShare",
              "100% while secondary emission factor sources are listed. That holds only "
              "if emissions from primary activity data times a secondary factor count as "
              "primary; receivers read this differently, so say which convention you used "
              "(for example in comment)")
    if sources is not None:
        if not isinstance(sources, list) or not sources:
            E("pcf.secondaryEmissionFactorSources", "if defined, must be a non-empty list")
        else:
            for s in sources:
                if not isinstance(s, dict) or not s.get("name") or not s.get("version"):
                    E("pcf.secondaryEmissionFactorSources", f"{s!r} needs a name and a version")

    exempt = _num(pcf, "exemptedEmissionsPercent")
    if exempt is not None:
        if not 0 <= exempt <= 100:
            E("pcf.exemptedEmissionsPercent", "must be between 0 and 100")
        if exempt > 0 and not pcf.get("exemptedEmissionsDescription"):
            W("pcf.exemptedEmissionsDescription", "say what was excluded and why")

    if pcf.get("packagingEmissionsIncluded") is False and "packagingGhgEmissions" in pcf:
        E("pcf.packagingGhgEmissions", "MUST be undefined when packagingEmissionsIncluded is false")
    if pcf.get("packagingEmissionsIncluded") is True and "packagingGhgEmissions" not in pcf:
        W("pcf.packagingGhgEmissions", "SHOULD be given when packaging is included")

    dqi = pcf.get("dqi")
    if dqi is None:
        I("pcf.dqi", "data quality indicators become SHALL by the end of 2027")
    elif isinstance(dqi, dict):
        for k in ("technologicalDQR", "geographicalDQR", "temporalDQR"):
            v = _num(dqi, k)
            if v is None:
                E(f"pcf.dqi.{k}", "required decimal string")
            elif not 1 <= v <= 5:
                E(f"pcf.dqi.{k}", "must be between 1 and 5")
    if not pcf.get("allocationRulesDescription"):
        W("pcf.allocationRulesDescription",
          "SHOULD describe how shared activities were allocated to the declared unit")
    if not pcf.get("boundaryProcessesDescription"):
        W("pcf.boundaryProcessesDescription", "say which processes are inside the boundary")

    for i, ext in enumerate(doc.get("extensions") or []):
        f = f"extensions[{i}]"
        if not isinstance(ext, dict):
            E(f, "must be an object")
            continue
        for k in ("specVersion", "dataSchema", "data"):
            if k not in ext:
                E(f"{f}.{k}", "required field missing")
        ds = str(ext.get("dataSchema", ""))
        if not ds.startswith("https://"):
            E(f"{f}.dataSchema", "must be the URL of a publicly accessible schema file")
        elif re.search(r"//(www\.)?example\.(org|com)/", ds):
            W(f"{f}.dataSchema", "points at example.org; a receiver cannot fetch it")
    return out


def errors(findings: list[Finding]) -> list[Finding]:
    return [f for f in findings if f.level == "error"]


def fetch_pact_spec(cache_dir: str, timeout: float = 30.0) -> str:
    """Download the PACT v3 OpenAPI file at the pinned commit; return its path."""
    import os
    import urllib.request
    os.makedirs(cache_dir, exist_ok=True)
    path = os.path.join(cache_dir, f"pact_v3_openapi_{SPEC_COMMIT[:12]}.yaml")
    if not os.path.exists(path):
        with urllib.request.urlopen(SPEC_URL, timeout=timeout) as r:
            data = r.read()
        with open(path, "wb") as fh:
            fh.write(data)
    return path


def validate_schema(doc: dict, spec_path: str) -> list[str]:
    """Validate against the official schema. Needs pyyaml and jsonschema."""
    import yaml
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource

    with open(spec_path, encoding="utf-8") as fh:
        spec = yaml.safe_load(fh)
    root = {"$schema": "https://json-schema.org/draft/2020-12/schema",
            "components": spec["components"],
            "$ref": "#/components/schemas/ProductFootprint"}
    v = Draft202012Validator(root, registry=Registry().with_resource(
        "", Resource.from_contents(root)))
    return [f"{'/'.join(map(str, e.absolute_path)) or '(root)'}: {e.message}"
            for e in v.iter_errors(doc)]
