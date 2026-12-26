#!/usr/bin/env python3
"""Freeze plan.json for the medicaid-nadac build.

Profiles the two pinned NADAC edition CSVs with the audited strict parse
(read_csv all_varchar=true, header=true, delim=',', quote='"', escape='"',
strict_mode=true) and freezes every control the build re-asserts. Nothing is
derived at build time that is not pinned here.

Usage: python tools/freeze_plan.py --raw DIR [--catalog catalog-targets.json]
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path

import duckdb

REPO = Path(__file__).resolve().parent.parent

HEADER = ["NDC Description", "NDC", "NADAC Per Unit", "Effective Date", "Pricing Unit",
          "Pharmacy Type Indicator", "OTC", "Explanation Code",
          "Classification for Rate Setting", "Corresponding Generic Drug NADAC Per Unit",
          "Corresponding Generic Drug Effective Date", "As of Date"]

FILES = [
    {"table": "nadac_2025", "data_year": "2025",
     "dataset_uuid": "f38d0706-1239-442c-a3cc-40ef1b686ac0",
     "title": "NADAC (National Average Drug Acquisition Cost) 2025",
     "url": "https://download.medicaid.gov/data/nadac-national-average-drug-acquisition-cost-12-31-2025.csv",
     "edition": "final 2025 weekly file (as published 2025-12-31 edition)",
     "catalog_modified": "2025-12-30T15:25:00Z"},
    {"table": "nadac_2026", "data_year": "2026",
     "dataset_uuid": "fbb83258-11c7-47f5-8b18-5f8e79f7e704",
     "title": "NADAC (National Average Drug Acquisition Cost) 2026",
     "url": "https://download.medicaid.gov/data/nadac-national-average-drug-acquisition-cost-12-23-2026.csv",
     "edition": "latest available 2026 weekly file (as published 12-23-2026 edition; partial year)",
     "catalog_modified": "2026-12-21T18:07:00Z"},
]

LICENSE = "https://www.usa.gov/publicdomain/label/1.0/"
METHODOLOGY = "https://www.medicaid.gov/medicaid/nadac"
FAQ_NATIONAL = "https://www.medicaid.gov/faq/2020-04-09/91811"
CATALOG = "https://data.medicaid.gov/data.json"


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(chunk), b""):
            h.update(b)
    return h.hexdigest()


def strict_scan(path: Path) -> str:
    return (f"read_csv({str(path)!r}, all_varchar=true, header=true, delim=',', "
            f"quote='\"', escape='\"', strict_mode=true)")


def profile(con: duckdb.DuckDBPyConnection, path: Path) -> dict:
    scan = strict_scan(path)
    cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {scan}").fetchall()]
    assert cols == HEADER, f"header drift: {cols}"
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE rates AS
        SELECT NDC AS ndc,
               strptime("As of Date", '%m/%d/%Y')::date AS dt,
               strptime("Effective Date", '%m/%d/%Y')::date AS eff,
               "Pricing Unit" AS unit,
               "NADAC Per Unit"::decimal(19,7) AS price,
               "Corresponding Generic Drug NADAC Per Unit" AS gen_price_raw,
               "Corresponding Generic Drug Effective Date" AS gen_eff_raw,
               OTC AS otc, "Pharmacy Type Indicator" AS pti,
               "Classification for Rate Setting" AS cls,
               "Explanation Code" AS expl
        FROM {scan}""")
    n, ndcs, dates, dmin, dmax, fut, inv = con.execute(
        "SELECT count(*), count(DISTINCT ndc), count(DISTINCT dt), min(dt), max(dt), "
        "countif(eff > dt), countif(NOT regexp_full_match(ndc, '[0-9]{11}')) FROM rates").fetchone()
    dup, mixed = con.execute(
        "SELECT count(*), coalesce(countif(nu > 1), 0) FROM (SELECT dt, ndc, count(DISTINCT unit) nu "
        "FROM rates GROUP BY 1, 2 HAVING count(*) > 1)").fetchone()
    price_nonconforming = con.execute(
        r"""SELECT countif(NOT regexp_full_match(trim("NADAC Per Unit"), '[0-9]+(\.[0-9]{1,7})?'))
        FROM """ + scan).fetchone()[0]
    gen_blank, gen_eff_blank, gen_bad, gen_eff_bad = con.execute(
        r"""SELECT countif(gen_price_raw IS NULL OR trim(gen_price_raw) = ''),
               countif(gen_eff_raw IS NULL OR trim(gen_eff_raw) = ''),
               countif(gen_price_raw IS NOT NULL AND trim(gen_price_raw) <> ''
                       AND NOT regexp_full_match(trim(gen_price_raw), '[0-9]+(\.[0-9]{1,7})?')),
               countif(gen_eff_raw IS NOT NULL AND trim(gen_eff_raw) <> ''
                       AND try_strptime(gen_eff_raw, '%m/%d/%Y') IS NULL)
        FROM rates""").fetchone()
    units = {r[0]: r[1] for r in con.execute(
        "SELECT unit, count(*) FROM rates GROUP BY 1 ORDER BY 1").fetchall()}
    otc = {r[0]: r[1] for r in con.execute(
        "SELECT otc, count(*) FROM rates GROUP BY 1 ORDER BY 1").fetchall()}
    pti = {r[0]: r[1] for r in con.execute(
        "SELECT pti, count(*) FROM rates GROUP BY 1 ORDER BY 1").fetchall()}
    cls = {(r[0] if r[0] is not None else ""): r[1] for r in con.execute(
        "SELECT cls, count(*) FROM rates GROUP BY 1 ORDER BY 1 NULLS FIRST").fetchall()}
    as_of = [str(r[0]) for r in con.execute("SELECT DISTINCT dt FROM rates ORDER BY 1").fetchall()]
    gaps = []
    prev = None
    for d in as_of:
        if prev is not None:
            delta = (dt.date.fromisoformat(d) - dt.date.fromisoformat(prev)).days
            if delta > 7:
                gaps.append({"after": prev, "before": d, "days": delta})
        prev = d
    # rate periods observed with more than one distinct price for the same
    # NDC x effective date x unit WITHIN this edition = revisions to a
    # previously published effective period (reported, preserved, never merged)
    revised = con.execute(
        "SELECT count(*) FROM (SELECT ndc, eff, unit FROM (SELECT DISTINCT ndc, eff, unit, price "
        "FROM rates) GROUP BY 1, 2, 3 HAVING count(*) > 1)").fetchone()[0]
    rate_periods = con.execute(
        "SELECT count(*) FROM (SELECT DISTINCT ndc, eff, unit, price FROM rates)").fetchone()[0]
    return {
        "rows": n, "cols": len(cols), "header": HEADER,
        "controls": {
            "observations": n, "distinct_ndcs": ndcs, "as_of_dates": dates,
            "as_of_min": str(dmin), "as_of_max": str(dmax),
            "future_effective_rows": fut, "invalid_11digit_ndcs": inv,
            "duplicate_date_ndc_keys": dup, "mixed_unit_date_ndc_keys": mixed,
            "price_nonconforming_decimal197": price_nonconforming,
            "generic_price_blank": gen_blank, "generic_effective_blank": gen_eff_blank,
            "generic_price_nonconforming": gen_bad, "generic_effective_unparseable": gen_eff_bad,
            "rate_periods_distinct": rate_periods,
            "rate_periods_with_revised_price": revised,
        },
        "value_domains": {"pricing_unit": units, "otc": otc,
                          "pharmacy_type_indicator": pti,
                          "classification_for_rate_setting": cls},
        "as_of_dates_list": as_of,
        "missing_week_gaps": gaps,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True, type=Path)
    ap.add_argument("--catalog-extract", type=Path,
                    help="catalog-targets.json captured from data.medicaid.gov/data.json")
    ap.add_argument("--catalog-sha256")
    ap.add_argument("--catalog-retrieved")
    args = ap.parse_args()

    con = duckdb.connect()
    con.execute("SET memory_limit='3GB'; SET threads=2")
    files = []
    for spec in FILES:
        path = args.raw / spec["url"].rsplit("/", 1)[1]
        meta = {}
        hdr = path.with_name(path.name + ".headers")
        if hdr.exists():
            for line in hdr.read_text().splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    if k.lower() in ("last-modified", "etag"):
                        meta[k.lower().replace("-", "_")] = v.strip()
        retrieved = path.with_name(path.name + ".retrieved")
        item = dict(spec)
        item.update({
            "file": path.name, "bytes": path.stat().st_size, "sha256": sha256_file(path),
            "encoding": "utf-8", "license": LICENSE,
            "retrieved_utc": retrieved.read_text().strip() if retrieved.exists() else None,
            **meta,
            "grain": ["As of Date", "NDC"],
        })
        print(f"profiling {path.name} ...", flush=True)
        item.update(profile(con, path))
        files.append(item)
        print(json.dumps(item["controls"], indent=1), flush=True)

    plan = {
        "frozen_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "catalog": {"url": CATALOG, "sha256": args.catalog_sha256,
                    "retrieved_utc": args.catalog_retrieved},
        "license": LICENSE,
        "methodology": METHODOLOGY,
        "national_total_faq": FAQ_NATIONAL,
        "landing": ["https://data.medicaid.gov/dataset/f38d0706-1239-442c-a3cc-40ef1b686ac0",
                    "https://data.medicaid.gov/dataset/fbb83258-11c7-47f5-8b18-5f8e79f7e704"],
        "publisher": "Centers for Medicare & Medicaid Services, data.medicaid.gov",
        "parse": "read_csv(all_varchar=true, header=true, delim=',', quote='\"', escape='\"', "
                 "strict_mode=true) + force_not_null on every source column (blanks load as '')",
        "files": files,
        "total_rows": sum(f["rows"] for f in files),
    }
    if args.catalog_extract and args.catalog_extract.exists():
        plan["catalog_entries"] = json.loads(args.catalog_extract.read_text(encoding="utf-8"))
    out = REPO / "plan.json"
    out.write_text(json.dumps(plan, indent=1) + "\n", encoding="utf-8")
    print(f"frozen -> {out} (total_rows={plan['total_rows']:,})")


if __name__ == "__main__":
    main()
