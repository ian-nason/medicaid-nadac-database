# medicaid-nadac data dictionary

Source: NADAC (National Average Drug Acquisition Cost) weekly reference files, data.medicaid.gov (public domain, https://www.usa.gov/publicdomain/label/1.0/). Methodology and cadence: https://www.medicaid.gov/medicaid/nadac.
Observation grain: source vintage x as-of date x NDC (verified unique, zero duplicates). Repeated weekly observations of an unchanged rate are data, not duplicates; `nadac_rate_periods` is the separate rate-CHANGE view (one row per vintage x NDC x effective date x pricing unit x price with first/last as-of date). A rate period that appears with more than one price within a vintage is a published revision of a prior effective period, preserved as separate rows: 2025: 6, 2026: 1.
Prices are per pricing unit (EA / ML / GM) and are NEVER comparable across units. All source columns are exact VARCHAR copies (blanks '' are empty source cells, never zero; NDCs keep leading zeros). Derived typed columns: as_of_date, effective_date, nadac_per_unit (DECIMAL(19,7), exact), corresponding_generic_* (NULL when blank) and future_effective (effective date AFTER the as-of date: 2025: 171, 2026: 36 rows, preserved and flagged; exclude them from contemporaneous price examples).
2025 weekly cadence gaps over 7 days: none. The 2026 table is the latest available weekly file (latest available 2026 weekly file (as published 12-23-2026 edition; partial year)) and is a PARTIAL year: 51 observed weekly as-of dates, 2026-01-07..2026-12-23. NADAC is a weekly national acquisition-cost BENCHMARK based on retail-pharmacy invoice surveys: it cannot establish claim-date costs, pharmacy margins or net Medicaid spending, and it contains no rebates.

## nadac_2025

NADAC weekly reference file for calendar year 2025 (final 2025 weekly file (as published 2025-12-31 edition)), exact VARCHAR copy of the official data.medicaid.gov CSV. One row per as-of date x NDC: the national average drug acquisition cost per pricing unit in effect at that weekly snapshot, with pharmacy type, OTC flag, explanation codes, brand/generic classification for rate setting and the corresponding-generic reference fields. Repeated weekly observations of the same rate are data, not duplicates: use nadac_rate_periods for rate CHANGES. 171 rows carry an effective date AFTER the as-of date (future_effective = TRUE); they are preserved and flagged, and contemporaneous price examples must exclude them. Blanks '' are empty source cells (mostly the corresponding-generic fields), never zero.

Rows: 1,608,416

| Column | Type | Nulls | Example | Join |
|--------|------|-------|---------|------|
| NDC Description | VARCHAR | 0.0% | 12HR NASAL DECONGEST ER 120 MG |  |
| NDC | VARCHAR | 0.0% | 00002143380 | 11-digit National Drug Code as published (TEXT, leading zeros kept); joins medicaid-sdud NDC and equals Labeler+Product+Package there |
| NADAC Per Unit | VARCHAR | 0.0% | 0.00142 |  |
| Effective Date | VARCHAR | 0.0% | 01/01/2024 | verbatim MM/DD/YYYY first date the price applies; typed copy: effective_date; can FOLLOW the as-of date (future_effective = TRUE) |
| Pricing Unit | VARCHAR | 0.0% | EA | EA / ML / GM - prices per unit are NEVER comparable across units |
| Pharmacy Type Indicator | VARCHAR | 0.0% | C/I |  |
| OTC | VARCHAR | 0.0% | N |  |
| Explanation Code | VARCHAR | 0.0% | 1 |  |
| Classification for Rate Setting | VARCHAR | 0.0% | B |  |
| Corresponding Generic Drug NADAC Per Unit | VARCHAR | 0.0% |  |  |
| Corresponding Generic Drug Effective Date | VARCHAR | 0.0% |  |  |
| As of Date | VARCHAR | 0.0% | 01/01/2025 | verbatim MM/DD/YYYY publication snapshot date of the weekly NADAC file this row appeared in; typed copy: as_of_date |
| source_edition | VARCHAR | 0.0% | final 2025 weekly file (as published 2025-12-31 edition) | edition label; joins sources.edition |
| source_dataset_id | VARCHAR | 0.0% | f38d0706-1239-442c-a3cc-40ef1b686ac0 | data.medicaid.gov dataset identifier; joins sources.dataset_uuid |
| as_of_date | DATE | 0.0% | 2025-01-01 | derived DATE copy of 'As of Date'; grain column |
| effective_date | DATE | 0.0% | 2024-01-01 | derived DATE copy of 'Effective Date' |
| nadac_per_unit | DECIMAL(19,7) | 0.0% | 0.0014200 | derived DECIMAL(19,7) copy of 'NADAC Per Unit' (exact, full precision) |
| corresponding_generic_nadac_per_unit | DECIMAL(19,7) | 96.3% | 0.0040800 |  |
| corresponding_generic_effective_date | DATE | 96.3% | 2024-04-17 |  |
| future_effective | BOOLEAN | 0.0% | false | TRUE when effective_date > as_of_date (preserved + flagged; exclude from contemporaneous examples) |

## nadac_2026

NADAC weekly reference file for calendar year 2026 (latest available 2026 weekly file (as published 12-23-2026 edition; partial year)), exact VARCHAR copy of the official data.medicaid.gov CSV. One row per as-of date x NDC: the national average drug acquisition cost per pricing unit in effect at that weekly snapshot, with pharmacy type, OTC flag, explanation codes, brand/generic classification for rate setting and the corresponding-generic reference fields. Repeated weekly observations of the same rate are data, not duplicates: use nadac_rate_periods for rate CHANGES. 36 rows carry an effective date AFTER the as-of date (future_effective = TRUE); they are preserved and flagged, and contemporaneous price examples must exclude them. Blanks '' are empty source cells (mostly the corresponding-generic fields), never zero.

Rows: 1,539,703

| Column | Type | Nulls | Example | Join |
|--------|------|-------|---------|------|
| NDC Description | VARCHAR | 0.0% | 12HR NASAL DECONGEST ER 120 MG |  |
| NDC | VARCHAR | 0.0% | 00002143380 | 11-digit National Drug Code as published (TEXT, leading zeros kept); joins medicaid-sdud NDC and equals Labeler+Product+Package there |
| NADAC Per Unit | VARCHAR | 0.0% | 0.00147 |  |
| Effective Date | VARCHAR | 0.0% | 01/01/2025 | verbatim MM/DD/YYYY first date the price applies; typed copy: effective_date; can FOLLOW the as-of date (future_effective = TRUE) |
| Pricing Unit | VARCHAR | 0.0% | EA | EA / ML / GM - prices per unit are NEVER comparable across units |
| Pharmacy Type Indicator | VARCHAR | 0.0% | C/I |  |
| OTC | VARCHAR | 0.0% | N |  |
| Explanation Code | VARCHAR | 0.0% | 1 |  |
| Classification for Rate Setting | VARCHAR | 0.0% | B |  |
| Corresponding Generic Drug NADAC Per Unit | VARCHAR | 0.0% |  |  |
| Corresponding Generic Drug Effective Date | VARCHAR | 0.0% |  |  |
| As of Date | VARCHAR | 0.0% | 01/07/2026 | verbatim MM/DD/YYYY publication snapshot date of the weekly NADAC file this row appeared in; typed copy: as_of_date |
| source_edition | VARCHAR | 0.0% | latest available 2026 weekly file (as published 12-23-2026 edition; partial y... | edition label; joins sources.edition |
| source_dataset_id | VARCHAR | 0.0% | fbb83258-11c7-47f5-8b18-5f8e79f7e704 | data.medicaid.gov dataset identifier; joins sources.dataset_uuid |
| as_of_date | DATE | 0.0% | 2026-01-07 | derived DATE copy of 'As of Date'; grain column |
| effective_date | DATE | 0.0% | 2025-01-01 | derived DATE copy of 'Effective Date' |
| nadac_per_unit | DECIMAL(19,7) | 0.0% | 0.0014700 | derived DECIMAL(19,7) copy of 'NADAC Per Unit' (exact, full precision) |
| corresponding_generic_nadac_per_unit | DECIMAL(19,7) | 96.6% | 0.0043700 |  |
| corresponding_generic_effective_date | DATE | 96.6% | 2025-02-19 |  |
| future_effective | BOOLEAN | 0.0% | false | TRUE when effective_date > as_of_date (preserved + flagged; exclude from contemporaneous examples) |

## sources

One row per pinned official NADAC source file: data.medicaid.gov dataset identity, download URL, SHA-256, bytes, HTTP Last-Modified/ETag, retrieval instant, catalog modified date, public-domain license URL, methodology link, row count and declared grain.

Rows: 2

| Column | Type | Nulls | Example | Join |
|--------|------|-------|---------|------|
| table_name | VARCHAR | 0.0% | nadac_2025 |  |
| title | VARCHAR | 0.0% | NADAC (National Average Drug Acquisition Cost) 2025 |  |
| edition | VARCHAR | 0.0% | final 2025 weekly file (as published 2025-12-31 edition) |  |
| data_year | VARCHAR | 0.0% | 2025 |  |
| dataset_uuid | VARCHAR | 0.0% | f38d0706-1239-442c-a3cc-40ef1b686ac0 |  |
| url | VARCHAR | 0.0% | https://download.medicaid.gov/data/nadac-national-average-drug-acquisition-co... |  |
| source_file | VARCHAR | 0.0% | nadac-national-average-drug-acquisition-cost-12-23-2026.csv |  |
| bytes | BIGINT | 0.0% | 133485403 |  |
| sha256 | VARCHAR | 0.0% | 317c0387d2005b18ade760029bf61b3ff5a3aab74ef96e322d319432c410ed80 |  |
| last_modified | VARCHAR | 0.0% | Mon, 21 Dec 2026 17:21:08 GMT |  |
| etag | VARCHAR | 0.0% | "16b8b59e6a13a9c588b841fbb8f30e30:1767107824.693961" |  |
| retrieved_utc | VARCHAR | 0.0% | 2026-12-26T19:47:08Z |  |
| catalog_modified | VARCHAR | 0.0% | 2025-12-30T15:25:00Z |  |
| license | VARCHAR | 0.0% | https://www.usa.gov/publicdomain/label/1.0/ |  |
| methodology | VARCHAR | 0.0% | https://www.medicaid.gov/medicaid/nadac |  |
| rows | BIGINT | 0.0% | 1539703 |  |
| cols | INTEGER | 0.0% | 12 |  |
| grain | VARCHAR | 0.0% | As of Date + NDC |  |
| as_of_dates | INTEGER | 0.0% | 51 |  |
| as_of_min | VARCHAR | 0.0% | 2025-01-01 |  |
| as_of_max | VARCHAR | 0.0% | 2025-12-31 |  |
