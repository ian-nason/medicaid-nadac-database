import json
import os
import sys
from pathlib import Path

import duckdb
import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

PLAN = json.loads((REPO / "plan.json").read_text(encoding="utf-8"))

# audit controls of 2026-12-26 (codex-audit-20261226/medicaid-pilot.json),
# re-asserted against the frozen plan: the 2025 source bytes are hash-identical
# to the audited file, so every audited count must replicate exactly.
AUDIT_2025 = {
    "observations": 1_608_416,
    "distinct_ndcs": 33_498,
    "as_of_dates": 53,
    "as_of_min": "2025-01-01",
    "as_of_max": "2025-12-31",
    "future_effective_rows": 171,
    "invalid_11digit_ndcs": 0,
    "duplicate_date_ndc_keys": 0,
    "mixed_unit_date_ndc_keys": 0,
}
AUDIT_2025_SHA256 = "317c0387d2005b18ade760029bf61b3ff5a3aab74ef96e322d319432c410ed80"
AUDIT_2025_BYTES = 139_475_442


def plan_file(year: str) -> dict:
    return next(f for f in PLAN["files"] if f["data_year"] == year)


def test_plan_integrity():
    files = PLAN["files"]
    assert [f["data_year"] for f in files] == ["2025", "2026"]
    assert PLAN["total_rows"] == sum(f["rows"] for f in files)
    for f in files:
        assert f["grain"] == ["As of Date", "NDC"]
        assert f["sha256"] and f["bytes"] > 0
        assert f["license"] == "https://www.usa.gov/publicdomain/label/1.0/"
        assert len(f["header"]) == 12 == f["cols"]
        c = f["controls"]
        assert c["observations"] == f["rows"]
        assert c["duplicate_date_ndc_keys"] == 0
        assert c["mixed_unit_date_ndc_keys"] == 0
        assert c["invalid_11digit_ndcs"] == 0
        assert c["price_nonconforming_decimal197"] == 0  # DECIMAL(19,7) is exact
        # the generic price and generic effective date are blank together
        assert c["generic_price_blank"] == c["generic_effective_blank"]
        assert len(f["as_of_dates_list"]) == c["as_of_dates"]


def test_2025_matches_audit_exactly():
    f = plan_file("2025")
    assert f["sha256"] == AUDIT_2025_SHA256
    assert f["bytes"] == AUDIT_2025_BYTES
    for key, want in AUDIT_2025.items():
        assert f["controls"][key] == want, key


def test_2026_partial_year_is_labeled():
    f = plan_file("2026")
    assert "partial year" in f["edition"]
    c = f["controls"]
    assert c["as_of_min"].startswith("2026-")
    assert c["as_of_max"].startswith("2026-")
    # the plan freezes the observed weeks so the label can never go stale silently
    assert c["as_of_dates"] == len(f["as_of_dates_list"])


def test_weekly_cadence_gaps_are_frozen():
    for f in PLAN["files"]:
        import datetime as dt
        dates = [dt.date.fromisoformat(d) for d in f["as_of_dates_list"]]
        assert dates == sorted(dates)
        gaps = [{"after": str(a), "before": str(b), "days": (b - a).days}
                for a, b in zip(dates, dates[1:]) if (b - a).days > 7]
        assert gaps == f["missing_week_gaps"]


def test_future_effective_rows_against_built_db():
    """The 171 audited 2025 future-effective rows are preserved AND flagged."""
    db = os.environ.get("NADAC_DB")
    if not db or not Path(db).exists():
        pytest.skip("set NADAC_DB to the built medicaid-nadac.duckdb")
    con = duckdb.connect(db, read_only=True)
    n25 = con.execute("SELECT countif(future_effective) FROM nadac_2025").fetchone()[0]
    assert n25 == 171
    # flag definition is exactly effective_date > as_of_date, on derived columns
    mism = con.execute(
        "SELECT countif(future_effective <> (effective_date > as_of_date)) FROM nadac").fetchone()[0]
    assert mism == 0
    # flagged rows are preserved verbatim (they exist with their source text)
    sample = con.execute(
        'SELECT "Effective Date", "As of Date" FROM nadac_2025 WHERE future_effective LIMIT 1').fetchone()
    assert sample is not None
    con.close()


def test_built_db_controls():
    db = os.environ.get("NADAC_DB")
    if not db or not Path(db).exists():
        pytest.skip("set NADAC_DB to the built medicaid-nadac.duckdb")
    con = duckdb.connect(db, read_only=True)
    for f in PLAN["files"]:
        t, c = f["table"], f["controls"]
        assert con.execute(f'SELECT count(*) FROM "{t}"').fetchone()[0] == c["observations"]
        assert con.execute(f'SELECT count(*) FROM (SELECT as_of_date, NDC FROM "{t}" '
                           f"GROUP BY 1,2 HAVING count(*) > 1)").fetchone()[0] == 0
        assert con.execute(f'SELECT count(DISTINCT as_of_date) FROM "{t}"').fetchone()[0] == c["as_of_dates"]
    # rate-change view stays separate: it never multiplies observations
    rp = con.execute("SELECT count(*), sum(weeks_observed) FROM nadac_rate_periods").fetchone()
    assert rp[0] == sum(f["controls"]["rate_periods_distinct"] for f in PLAN["files"])
    assert rp[1] == PLAN["total_rows"]
    # prices are never mixed across units inside a rate period row
    assert con.execute("SELECT count(*) FROM (SELECT NDC, effective_date, source_dataset_id, "
                       "pricing_unit, nadac_per_unit FROM nadac_rate_periods GROUP BY ALL "
                       "HAVING count(*) > 1)").fetchone()[0] == 0
    con.close()
