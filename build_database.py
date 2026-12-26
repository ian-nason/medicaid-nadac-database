#!/usr/bin/env python3
"""Build the medicaid-nadac DuckDB database.

Scope (frozen in ``plan.json``):

* ``nadac_2025`` / ``nadac_2026`` - the official NADAC (National Average Drug
  Acquisition Cost) weekly reference files published per calendar year on
  data.medicaid.gov, one exact-copy table per source vintage. Observation
  grain: source vintage x as-of date x NDC (verified unique). Every source
  column is an exact VARCHAR copy under its source name (blanks load as '',
  never NULL; 11-digit NDCs keep leading zeros), plus row provenance
  ``source_edition`` / ``source_dataset_id`` and derived typed columns:

  - ``as_of_date`` / ``effective_date`` (DATE, parsed from the verbatim
    MM/DD/YYYY columns, zero unparseable rows frozen in the plan)
  - ``nadac_per_unit`` (DECIMAL(19,7), exact: the plan freezes that every
    source price string conforms to at most 7 decimal places)
  - ``corresponding_generic_nadac_per_unit`` (DECIMAL(19,7), NULL when blank)
  - ``corresponding_generic_effective_date`` (DATE, NULL when blank)
  - ``future_effective`` (BOOLEAN: effective_date > as_of_date; those rows are
    PRESERVED and FLAGGED - 171 in the 2025 file - and must be excluded from
    contemporaneous price examples)

* ``sources`` - one row per pinned official file (URL, SHA-256, bytes, HTTP
  Last-Modified/ETag, retrieval instant, catalog identity and public-domain
  license URL, methodology link).

* views: ``nadac`` (UNION ALL of both vintages), ``nadac_rate_periods`` (one
  row per vintage x NDC x effective date x pricing unit x price with first/last
  as-of date and weeks observed - the rate-CHANGE view, kept separate from the
  repeated weekly observations), ``nadac_weeks`` (one row per vintage x as-of
  date: the weekly snapshot index used to label partial years).

Parsing is the audited strict quoted-CSV read (all_varchar, header, delim=',',
quote='"', escape='"', strict_mode=true) plus force_not_null; a second
independent reader (python csv) must agree cell-for-cell (order-free streaming
row-digest multiset equality) before anything is kept.

Usage: python build_database.py --workdir WORK [--raw DIR] [--skip-gzip]
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import gzip
import hashlib
import json
import shutil
from pathlib import Path

import duckdb
from datapond_build import (Checker, build_columns_table, connect,
                            ensure_metadata, export_dictionary)
from datapond_build.publish import detect_build_provenance

REPO = Path(__file__).resolve().parent
PLAN_PATH = REPO / "plan.json"
DB_NAME = "medicaid-nadac.duckdb"
DEFAULT_RAW = Path("/mnt/c/Users/ignna/datapond-host-scratch/run-20261226b-fable/medicaid/raw")

DERIVED = ["as_of_date", "effective_date", "nadac_per_unit",
           "corresponding_generic_nadac_per_unit", "corresponding_generic_effective_date",
           "future_effective"]

JOIN_HINTS = {
    "NDC": "11-digit National Drug Code as published (TEXT, leading zeros kept); joins "
           "medicaid-sdud NDC and equals Labeler+Product+Package there",
    "As of Date": "verbatim MM/DD/YYYY publication snapshot date of the weekly NADAC file "
                  "this row appeared in; typed copy: as_of_date",
    "Effective Date": "verbatim MM/DD/YYYY first date the price applies; typed copy: "
                      "effective_date; can FOLLOW the as-of date (future_effective = TRUE)",
    "Pricing Unit": "EA / ML / GM - prices per unit are NEVER comparable across units",
    "as_of_date": "derived DATE copy of 'As of Date'; grain column",
    "effective_date": "derived DATE copy of 'Effective Date'",
    "nadac_per_unit": "derived DECIMAL(19,7) copy of 'NADAC Per Unit' (exact, full precision)",
    "future_effective": "TRUE when effective_date > as_of_date (preserved + flagged; exclude "
                        "from contemporaneous examples)",
    "source_edition": "edition label; joins sources.edition",
    "source_dataset_id": "data.medicaid.gov dataset identifier; joins sources.dataset_uuid",
}

TABLE_DESC = (
    "NADAC weekly reference file for calendar year {year} ({edition}), exact VARCHAR copy of "
    "the official data.medicaid.gov CSV. One row per as-of date x NDC: the national average "
    "drug acquisition cost per pricing unit in effect at that weekly snapshot, with pharmacy "
    "type, OTC flag, explanation codes, brand/generic classification for rate setting and the "
    "corresponding-generic reference fields. Repeated weekly observations of the same rate are "
    "data, not duplicates: use nadac_rate_periods for rate CHANGES. {fut} rows carry an "
    "effective date AFTER the as-of date (future_effective = TRUE); they are preserved and "
    "flagged, and contemporaneous price examples must exclude them. Blanks '' are empty source "
    "cells (mostly the corresponding-generic fields), never zero."
)

SOURCES_DESC = ("One row per pinned official NADAC source file: data.medicaid.gov dataset "
                "identity, download URL, SHA-256, bytes, HTTP Last-Modified/ETag, retrieval "
                "instant, catalog modified date, public-domain license URL, methodology link, "
                "row count and declared grain.")


def utcnow() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(chunk), b""):
            h.update(b)
    return h.hexdigest()


def quote(ident: str) -> str:
    return '"' + ident.replace('"', '""') + '"'


def row_digest_multiset(rows_iter) -> str:
    """Order-independent digest of a row multiset, streamed.

    Each row (a sequence of str cells) is hashed to 32 bytes; the per-row
    digests are sorted and hashed again. Memory: 32 bytes/row, never the cells.
    """
    digests = []
    for row in rows_iter:
        h = hashlib.sha256()
        for c in row:
            h.update(c.encode("utf-8"))
            h.update(b"\x1f")
        digests.append(h.digest())
    digests.sort()
    top = hashlib.sha256()
    for d in digests:
        top.update(d)
    return top.hexdigest()


def duckdb_rows(con, table: str, header: list[str], chunk: int = 100_000):
    cur = con.execute(f"SELECT {', '.join(quote(c) for c in header)} FROM {quote(table)}")
    while True:
        rows = cur.fetchmany(chunk)
        if not rows:
            break
        for r in rows:
            if any(c is None for c in r):
                raise SystemExit(f"{table}: NULL cell from DuckDB CSV load")
            yield r


def python_rows(path: Path, header: list[str]):
    with open(path, newline="", encoding="utf-8") as fh:
        rd = csv.reader(fh)
        file_header = next(rd)
        if file_header != header:
            raise SystemExit(f"{path.name}: header drift vs frozen plan")
        n = 0
        for row in rd:
            if len(row) != len(header):
                raise SystemExit(f"{path.name}: ragged row at data row {n + 1}")
            n += 1
            yield row


def ingest(con, item: dict, raw: Path, log) -> dict:
    table, header = item["table"], item["header"]
    path = raw / item["file"]
    size, digest = path.stat().st_size, sha256_file(path)
    if size != item["bytes"] or digest != item["sha256"]:
        raise SystemExit(f"{table}: source identity mismatch bytes={size} sha256={digest}")

    # strict audited parse + force_not_null; header names must equal the plan
    cols = ", ".join(repr(c) for c in header)
    scan = (f"read_csv({str(path)!r}, all_varchar=true, header=true, delim=',', "
            f"quote='\"', escape='\"', strict_mode=true, force_not_null=[{cols}])")
    got_cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM {scan}").fetchall()]
    if got_cols != header:
        raise SystemExit(f"{table}: parsed header {got_cols} != frozen plan")
    con.execute(f"DROP TABLE IF EXISTS {quote(table)}")
    con.execute(
        f"CREATE TABLE {quote(table)} AS SELECT *, "
        f"{item['edition']!r} AS source_edition, {item['dataset_uuid']!r} AS source_dataset_id "
        f"FROM {scan}")

    n = con.execute(f"SELECT count(*) FROM {quote(table)}").fetchone()[0]
    if n != item["rows"]:
        raise SystemExit(f"{table}: rows {n} != plan {item['rows']}")

    # cross-reader cell equality (order-free, streamed)
    py_count = 0

    def py_iter():
        nonlocal py_count
        for r in python_rows(path, header):
            py_count += 1
            yield r

    py_digest = row_digest_multiset(py_iter())
    if py_count != item["rows"]:
        raise SystemExit(f"{table}: python reader rows {py_count} != plan {item['rows']}")
    db_digest = row_digest_multiset(duckdb_rows(con, table, header))
    if db_digest != py_digest:
        raise SystemExit(f"{table}: cross-reader multiset mismatch")

    # derived typed columns (verbatim columns stay untouched)
    con.execute(f"""
        ALTER TABLE {quote(table)} ADD COLUMN as_of_date DATE;
        ALTER TABLE {quote(table)} ADD COLUMN effective_date DATE;
        ALTER TABLE {quote(table)} ADD COLUMN nadac_per_unit DECIMAL(19,7);
        ALTER TABLE {quote(table)} ADD COLUMN corresponding_generic_nadac_per_unit DECIMAL(19,7);
        ALTER TABLE {quote(table)} ADD COLUMN corresponding_generic_effective_date DATE;
        ALTER TABLE {quote(table)} ADD COLUMN future_effective BOOLEAN;
    """)
    con.execute(f"""
        UPDATE {quote(table)} SET
          as_of_date = CAST(try_strptime("As of Date", '%m/%d/%Y') AS DATE),
          effective_date = CAST(try_strptime("Effective Date", '%m/%d/%Y') AS DATE),
          nadac_per_unit = CAST("NADAC Per Unit" AS DECIMAL(19,7)),
          corresponding_generic_nadac_per_unit =
            CASE WHEN trim("Corresponding Generic Drug NADAC Per Unit") = '' THEN NULL
                 ELSE CAST("Corresponding Generic Drug NADAC Per Unit" AS DECIMAL(19,7)) END,
          corresponding_generic_effective_date =
            CASE WHEN trim("Corresponding Generic Drug Effective Date") = '' THEN NULL
                 ELSE CAST(try_strptime("Corresponding Generic Drug Effective Date",
                                        '%m/%d/%Y') AS DATE) END
    """)
    con.execute(f"UPDATE {quote(table)} SET future_effective = (effective_date > as_of_date)")

    ck = Checker(f"{table} frozen controls")
    c = item["controls"]
    t = quote(table)
    ck.query(con, "required derived columns never NULL",
             f"SELECT countif(as_of_date IS NULL OR effective_date IS NULL OR "
             f"nadac_per_unit IS NULL OR future_effective IS NULL) FROM {t}", lambda v: v == 0)
    ck.query(con, f"observations = {c['observations']:,}",
             f"SELECT count(*) FROM {t}", lambda v: v == c["observations"])
    ck.query(con, f"distinct NDCs = {c['distinct_ndcs']:,}",
             f"SELECT count(DISTINCT NDC) FROM {t}", lambda v: v == c["distinct_ndcs"])
    ck.query(con, f"as-of dates = {c['as_of_dates']} ({c['as_of_min']}..{c['as_of_max']})",
             f"SELECT count(DISTINCT as_of_date) FROM {t}", lambda v: v == c["as_of_dates"])
    ck.query(con, "as-of range matches plan",
             f"SELECT min(as_of_date)::varchar || '..' || max(as_of_date)::varchar FROM {t}",
             lambda v: v == f"{c['as_of_min']}..{c['as_of_max']}")
    ck.query(con, f"future-effective rows = {c['future_effective_rows']} (preserved + flagged)",
             f"SELECT countif(future_effective) FROM {t}",
             lambda v: v == c["future_effective_rows"])
    ck.query(con, "zero invalid 11-digit NDCs",
             f"SELECT countif(NOT regexp_full_match(NDC, '[0-9]{{11}}')) FROM {t}",
             lambda v: v == c["invalid_11digit_ndcs"] == 0)
    ck.query(con, "zero duplicate as-of date x NDC keys",
             f"SELECT count(*) FROM (SELECT as_of_date, NDC FROM {t} "
             f"GROUP BY 1, 2 HAVING count(*) > 1)", lambda v: v == 0)
    ck.query(con, "price text is exact in DECIMAL(19,7): typed value casts back equal",
             f"SELECT countif(trim(\"NADAC Per Unit\")::decimal(19,7) <> nadac_per_unit) FROM {t}",
             lambda v: v == 0)
    ck.query(con, f"generic price blank in {c['generic_price_blank']:,} rows (NULL typed)",
             f"SELECT countif(corresponding_generic_nadac_per_unit IS NULL) FROM {t}",
             lambda v: v == c["generic_price_blank"])
    ck.query(con, f"generic effective date blank in {c['generic_effective_blank']:,} rows",
             f"SELECT countif(corresponding_generic_effective_date IS NULL) FROM {t}",
             lambda v: v == c["generic_effective_blank"])
    ck.query(con, "pricing units exactly as frozen (no new unit may enter silently)",
             f"SELECT string_agg(DISTINCT \"Pricing Unit\", ',' ORDER BY \"Pricing Unit\") FROM {t}",
             lambda v: v == ",".join(sorted(item["value_domains"]["pricing_unit"])))
    ck.report()
    ck.exit_if_failed()

    log(f"  {table}: {n:,} rows OK (grain=as_of_date x NDC; "
        f"{c['future_effective_rows']} future-effective flagged)")
    return {"table": table, "rows": n, "sha256": digest, "bytes": size,
            "grain": item["grain"], "checked_utc": utcnow()}


def gzip_source(item: dict, raw: Path, out_dir: Path) -> dict:
    src = raw / item["file"]
    dst = out_dir / f"{item['table']}.csv.gz"
    with open(src, "rb") as fi, open(dst, "wb") as fo:
        gz = gzip.GzipFile(fileobj=fo, mode="wb", compresslevel=9, mtime=0)
        shutil.copyfileobj(fi, gz)
        gz.close()
    h = hashlib.sha256()
    with gzip.open(dst, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    if h.hexdigest() != item["sha256"]:
        raise SystemExit(f"{item['table']}: gzip roundtrip mismatch")
    return {"member": item["file"], "gz": dst.name, "gz_bytes": dst.stat().st_size,
            "gz_sha256": sha256_file(dst), "member_sha256": item["sha256"]}


def build_sources_table(con, plan: dict) -> None:
    con.execute("DROP TABLE IF EXISTS sources")
    con.execute("""
        CREATE TABLE sources (
          table_name VARCHAR, title VARCHAR, edition VARCHAR, data_year VARCHAR,
          dataset_uuid VARCHAR, url VARCHAR, source_file VARCHAR, bytes BIGINT,
          sha256 VARCHAR, last_modified VARCHAR, etag VARCHAR, retrieved_utc VARCHAR,
          catalog_modified VARCHAR, license VARCHAR, methodology VARCHAR,
          rows BIGINT, cols INTEGER, grain VARCHAR, as_of_dates INTEGER,
          as_of_min VARCHAR, as_of_max VARCHAR)""")
    for f in plan["files"]:
        c = f["controls"]
        con.execute("INSERT INTO sources VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [
            f["table"], f["title"], f["edition"], f["data_year"], f["dataset_uuid"], f["url"],
            f["file"], f["bytes"], f["sha256"], f.get("last_modified"), f.get("etag"),
            f["retrieved_utc"], f["catalog_modified"], f["license"], plan["methodology"],
            f["rows"], f["cols"], " + ".join(f["grain"]), c["as_of_dates"],
            c["as_of_min"], c["as_of_max"]])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workdir", required=True, type=Path)
    ap.add_argument("--raw", default=str(DEFAULT_RAW), type=Path)
    ap.add_argument("--skip-gzip", action="store_true")
    args = ap.parse_args()

    args.workdir.mkdir(parents=True, exist_ok=True)
    logf = open(args.workdir / "build.log", "a")

    def log(msg: str) -> None:
        line = f"{utcnow()} {msg}"
        print(line, flush=True)
        logf.write(line + "\n")
        logf.flush()

    plan = json.loads(PLAN_PATH.read_text(encoding="utf-8"))
    db_path = args.workdir / DB_NAME
    con = connect(db_path, fresh=True, memory_limit="4GB", threads=2,
                  temp_dir=args.workdir / "duckdb_tmp")
    log(f"build start: {len(plan['files'])} files -> {db_path}")

    receipts, gzips = [], []
    for item in plan["files"]:
        receipts.append(ingest(con, item, args.raw, log))
        if not args.skip_gzip:
            gzips.append(gzip_source(item, args.raw, REPO / "sources"))

    build_sources_table(con, plan)
    assert con.execute("SELECT count(*) FROM sources").fetchone()[0] == len(plan["files"])

    tables = [f["table"] for f in plan["files"]]
    union = "\nUNION ALL\n".join(f"SELECT * FROM {quote(t)}" for t in tables)
    con.execute(f"CREATE OR REPLACE VIEW nadac AS {union}")
    con.execute("""
        CREATE OR REPLACE VIEW nadac_rate_periods AS
        SELECT source_edition, source_dataset_id, NDC,
               "Pricing Unit" AS pricing_unit, effective_date, nadac_per_unit,
               min(as_of_date) AS first_observed_as_of,
               max(as_of_date) AS last_observed_as_of, count(*) AS weeks_observed
        FROM nadac
        GROUP BY ALL""")
    con.execute("""
        CREATE OR REPLACE VIEW nadac_weeks AS
        SELECT source_edition, source_dataset_id, as_of_date, count(*) AS observations,
               count(DISTINCT NDC) AS ndcs
        FROM nadac GROUP BY 1, 2, 3""")

    views = ["nadac", "nadac_rate_periods", "nadac_weeks"]
    nv = con.execute("SELECT count(*) FROM nadac").fetchone()[0]
    if nv != plan["total_rows"]:
        raise SystemExit(f"view nadac: {nv} != {plan['total_rows']}")

    descriptions = {"sources": SOURCES_DESC}
    for f in plan["files"]:
        descriptions[f["table"]] = TABLE_DESC.format(
            year=f["data_year"], edition=f["edition"],
            fut=f["controls"]["future_effective_rows"])
    ensure_metadata(con, descriptions=descriptions,
                    source_url=plan["landing"][0],
                    license="United States government work - public domain "
                            "(https://www.usa.gov/publicdomain/label/1.0/)",
                    replace=True)
    build_columns_table(con, join_hints=JOIN_HINTS, quiet=True)

    y2026 = next(f for f in plan["files"] if f["data_year"] == "2026")
    gaps25 = next(f for f in plan["files"] if f["data_year"] == "2025")["missing_week_gaps"]
    gaps_note = ("2025 weekly cadence gaps over 7 days: " + ("none. " if not gaps25 else
                 "; ".join(f"{g['after']} -> {g['before']} ({g['days']} days)" for g in gaps25) + ". "))
    export_dictionary(con, REPO / "DICTIONARY.md",
                      title="medicaid-nadac data dictionary",
                      intro=[
                          "Source: NADAC (National Average Drug Acquisition Cost) weekly reference "
                          "files, data.medicaid.gov (public domain, "
                          "https://www.usa.gov/publicdomain/label/1.0/). Methodology and cadence: "
                          + plan["methodology"] + ".",
                          "Observation grain: source vintage x as-of date x NDC (verified unique, "
                          "zero duplicates). Repeated weekly observations of an unchanged rate are "
                          "data, not duplicates; `nadac_rate_periods` is the separate rate-CHANGE "
                          "view (one row per vintage x NDC x effective date x pricing unit x price "
                          "with first/last as-of date). A rate period that appears with more than "
                          "one price within a vintage is a published revision of a prior effective "
                          "period, preserved as separate rows: "
                          + ", ".join(f"{f['data_year']}: {f['controls']['rate_periods_with_revised_price']:,}"
                                      for f in plan["files"]) + ".",
                          "Prices are per pricing unit (EA / ML / GM) and are NEVER comparable "
                          "across units. All source columns are exact VARCHAR copies (blanks '' "
                          "are empty source cells, never zero; NDCs keep leading zeros). Derived "
                          "typed columns: as_of_date, effective_date, nadac_per_unit "
                          "(DECIMAL(19,7), exact), corresponding_generic_* (NULL when blank) and "
                          "future_effective (effective date AFTER the as-of date: "
                          + ", ".join(f"{f['data_year']}: {f['controls']['future_effective_rows']}"
                                      for f in plan["files"])
                          + " rows, preserved and flagged; exclude them from contemporaneous "
                          "price examples).",
                          gaps_note +
                          f"The 2026 table is the {y2026['edition']} and is a PARTIAL year: "
                          f"{y2026['controls']['as_of_dates']} observed weekly as-of dates, "
                          f"{y2026['controls']['as_of_min']}..{y2026['controls']['as_of_max']}. "
                          "NADAC is a weekly national acquisition-cost BENCHMARK based on "
                          "retail-pharmacy invoice surveys: it cannot establish claim-date costs, "
                          "pharmacy margins or net Medicaid spending, and it contains no rebates.",
                      ])

    ck = Checker("medicaid-nadac build gates")
    ck.query(con, f"sources rows = {len(plan['files'])}",
             "SELECT count(*) FROM sources", lambda v: v == len(plan["files"]))
    ck.query(con, f"nadac view covers all {plan['total_rows']:,} source rows",
             "SELECT count(*) FROM nadac", lambda v: v == plan["total_rows"])
    for f in plan["files"]:
        c = f["controls"]
        ck.query(con, f"{f['table']}: rate periods = {c['rate_periods_distinct']:,}",
                 f"SELECT count(*) FROM nadac_rate_periods WHERE source_dataset_id = "
                 f"'{f['dataset_uuid']}'", lambda v, w=c["rate_periods_distinct"]: v == w)
        ck.query(con, f"{f['table']}: weeks = {c['as_of_dates']}",
                 f"SELECT count(*) FROM nadac_weeks WHERE source_dataset_id = "
                 f"'{f['dataset_uuid']}'", lambda v, w=c["as_of_dates"]: v == w)
    ck.report()
    ck.exit_if_failed()
    con.close()

    # provenance fields at the TOP level (datapond-build 0.1.9: the publish
    # gate requires receipt.git_commit == the committed tree being published);
    # the receipt is written to the scratch workdir, never into the repo, so
    # the publishing tree stays clean; publication copies it into evidence/.
    receipt = {
        **detect_build_provenance("python build_database.py"),
        "plan_frozen_utc": plan["frozen_utc"],
        "db": DB_NAME,
        "db_bytes": db_path.stat().st_size,
        "db_sha256": sha256_file(db_path),
        "tables": receipts,
        "views": views,
        "gzip_sources": gzips,
        "duckdb": duckdb.__version__,
    }
    (args.workdir / "build-receipt.json").write_text(json.dumps(receipt, indent=1) + "\n")
    log(f"DONE db={db_path} bytes={receipt['db_bytes']} sha256={receipt['db_sha256']}")


if __name__ == "__main__":
    main()
