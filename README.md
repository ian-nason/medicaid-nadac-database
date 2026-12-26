# medicaid-nadac-database

Builds `Nason/medicaid-nadac-database` on Hugging Face: the official NADAC
(National Average Drug Acquisition Cost) weekly reference files for 2025
(final 2025-12-31 edition) and 2026 (latest available 12-23-2026 edition,
partial year) as one DuckDB database.

* Source: [data.medicaid.gov](https://data.medicaid.gov) NADAC per-year
  datasets (public domain,
  [US public domain label](https://www.usa.gov/publicdomain/label/1.0/)).
  Methodology and cadence: <https://www.medicaid.gov/medicaid/nadac>.
* Observation grain: source vintage x as-of date x NDC (verified unique).
  Repeated weekly observations are data; `nadac_rate_periods` is the separate
  rate-change view.
* 171 rows in the 2025 file carry an effective date AFTER the as-of date;
  they are preserved and flagged (`future_effective`) and excluded from
  contemporaneous examples.
* Parsing: strict quoted CSV (`all_varchar=true, header=true, delim=',',
  quote='"', escape='"', strict_mode=true`, `force_not_null` on every source
  column) cross-checked cell-for-cell against an independent python `csv`
  read (order-free row-digest multiset equality).

## Reproduce

```sh
uv sync
# raw files: locks/source-lock.json (URLs + SHA-256); or gunzip sources/*.csv.gz
.venv/bin/python tools/freeze_plan.py --raw RAWDIR     # re-freeze (only for a new edition)
.venv/bin/python build_database.py --workdir build --raw RAWDIR
NADAC_DB=build/medicaid-nadac.duckdb .venv/bin/pytest -q
```

`plan.json` freezes every control the build re-asserts (the 2025 file controls
replicate the codex-audit-20261226 pilot exactly). `examples/` holds the
NADAC x SDUD benchmark-coverage example shared with
[medicaid-sdud-database](https://github.com/ian-nason/medicaid-sdud-database),
including its frozen expected results and published exclusions.
