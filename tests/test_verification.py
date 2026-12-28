"""Verification tests for the Camden P2P spend and invoice-control project.

Run the pipeline first:  python scripts/run_pipeline.py
Then:                    python -m pytest tests -v
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import duckdb
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
TABLES = ROOT / "outputs" / "tables"
DB = ROOT / "outputs" / "camden_p2p.duckdb"
RAW = ROOT / "data" / "raw" / "camden_spend_fy2025_26.csv.gz"
README = (ROOT / "README.md").read_text(encoding="utf-8")
BRD = (ROOT / "docs" / "brd_user_stories_uat.md").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def summary() -> dict:
    p = TABLES / "pipeline_summary.json"
    assert p.exists(), "Run scripts/run_pipeline.py first"
    return json.loads(p.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def raw() -> pd.DataFrame:
    df = pd.read_csv(RAW, dtype=str, keep_default_na=False)
    df["amount"] = df["amount_gbp"].astype(float)
    df["supplier"] = df["beneficiary_name"].str.strip()
    df["unidentified"] = df["supplier"].str.upper().str.contains("REDACTED") | (df["supplier"] == "")
    return df


@pytest.fixture(scope="module")
def con():
    c = duckdb.connect(str(DB), read_only=True)
    yield c
    c.close()


def supplier_key(name: str) -> str:
    s = name.upper().replace("&", " AND ")
    s = re.sub(r"[^A-Z0-9 ]", " ", s)
    s = re.sub(r"\b(LIMITED|LTD|PLC|LLP|CIC|INC|CO|COMPANY)\b", " ", s)
    s = re.sub(r"^\s*THE\s+", "", s)
    return re.sub(r"\s+", " ", s).strip()


def m(x: float) -> str:
    return f"£{x / 1e6:.2f}m"


def p(x: float) -> str:
    return f"{x:.2f}%"


# ---------- independent recomputation in pandas ----------

def test_rows_and_total(raw, summary):
    assert len(raw) == summary["rows"] == 65631
    assert raw["unique_identifier"].is_unique
    assert round(raw["amount"].sum(), 2) == pytest.approx(summary["total_spend_gbp"], abs=0.01)
    assert (raw["amount"] >= 500).all()


def test_unidentified_suppliers(raw, summary):
    assert int(raw["unidentified"].sum()) == summary["redacted_supplier_lines"]
    assert round(raw.loc[raw["unidentified"], "amount"].sum(), 2) == pytest.approx(summary["redacted_supplier_spend_gbp"], abs=0.01)
    tokens = raw.loc[raw["supplier"].str.upper().str.contains("REDACTED"), "supplier"].unique()
    assert len(tokens) == summary["redaction_tokens"] == 3
    assert int((raw["supplier"] == "").sum()) == summary["blank_supplier_lines"] == 1


def test_named_suppliers_and_exact_duplicates(raw, summary):
    named = raw[~raw["unidentified"]].copy()
    named["key"] = named["supplier"].map(supplier_key)
    assert named["key"].nunique() == summary["named_suppliers"]
    g = named.groupby(["key", "amount_gbp", "payment_date", "purpose", "organisational_unit"]).size()
    dup = g[g > 1]
    assert len(dup) == summary["T01_groups"]
    assert int(dup.sum()) == summary["T01_lines"]


def test_pareto_independent(raw, con, summary):
    cmap = pd.read_csv(ROOT / "data" / "reference" / "purpose_category_map.csv")
    addr = set(cmap.loc[cmap["addressable"], "purpose"])
    df = raw[~raw["unidentified"] & raw["purpose"].str.strip().isin(addr)].copy()
    df["key"] = df["supplier"].map(supplier_key)
    s = df.groupby("key")["amount"].sum().sort_values(ascending=False)
    assert len(s) == summary["addressable_suppliers"]
    assert round(s.sum(), 2) == pytest.approx(summary["addressable_spend_gbp"], abs=0.01)
    cum = s.cumsum() / s.sum()
    assert int((cum < 0.80).sum()) + 1 == summary["suppliers_for_80pct"]
    assert round(100 * s.head(10).sum() / s.sum(), 2) == pytest.approx(summary["top10_share_pct"], abs=0.01)
    assert int((s < 10000).sum()) == summary["tail_suppliers"]


def test_category_map_complete(summary):
    cmap = pd.read_csv(ROOT / "data" / "reference" / "purpose_category_map.csv")
    assert cmap["purpose"].is_unique and len(cmap) == summary["purposes"] == 210
    assert summary["unmapped_lines"] == 0
    assert summary["other_unclassified_lines"] < 0.01 * summary["rows"]


def test_category_totals_reconcile(summary):
    cat = pd.read_csv(TABLES / "kpi_spend_by_category.csv")
    assert round(cat["spend_gbp"].sum(), 2) == pytest.approx(summary["total_spend_gbp"], abs=0.01)
    assert int(cat["lines"].sum()) == summary["rows"]


# ---------- control-test and queue rules ----------

def test_queue_rules(con, summary):
    q = con.execute("SELECT * FROM review_queue").df()
    assert len(q) == summary["QUEUE_lines"] and q["line_id"].is_unique
    assert summary["queue_high"] + summary["queue_medium"] == len(q)
    rec = set(con.execute("SELECT category FROM purpose_map WHERE recurring_schedule").df()["category"])
    only_t01 = q[q["tests"] == "T01"]
    assert not only_t01["category"].isin(rec).any(), "T01 must not queue recurring-schedule categories"
    high_expected = (q["test_count"] >= 2) | (q["amount_gbp"] >= 10000)
    assert ((q["priority"] == "High") == high_expected).all()
    unidentified = con.execute("SELECT COUNT(*) FROM review_queue r JOIN stg_spend s USING (line_id) WHERE s.is_redacted_supplier").fetchall()[0][0]
    assert unidentified == 0


def test_t03_bounds(con):
    g = con.execute("SELECT lines, max_line_gbp, combined_gbp FROM ctl_t03_split_groups").df()
    assert g["lines"].between(2, 5).all()
    assert (g["max_line_gbp"] < 30000).all() and (g["combined_gbp"] >= 30000).all()


def test_benford_shares(con, summary):
    b = con.execute("SELECT * FROM benford_first_digit").df()
    assert list(b["digit"]) == list(range(1, 10))
    assert b["observed_share"].sum() == pytest.approx(1.0)
    assert round(b["abs_dev"].mean(), 5) == summary["benford_mad"]


def test_veolia_example(con):
    r = con.execute(
        "SELECT lines, payment_date, amount_gbp, purpose FROM ctl_t01_exact_dup_groups "
        "WHERE NOT recurring_schedule AND amount_gbp >= 1000 ORDER BY excess_value_gbp DESC LIMIT 1"
    ).fetchall()[0]
    assert r[0] == 4 and str(r[1]) == "2025-09-01" and float(r[2]) == 1940998.07
    assert r[3] == "Third Party Payment Not Government"
    blank = con.execute("SELECT line_id, amount_gbp FROM stg_spend WHERE supplier_raw IS NULL OR supplier_raw = ''").fetchall()
    assert len(blank) == 1 and blank[0][0] == "sep-25-11315" and float(blank[0][1]) == 17395.07


# ---------- documentation numbers ----------

def readme_expectations(s: dict) -> list[str]:
    return [
        f"{s['rows']:,}", m(s["total_spend_gbp"]), f"{s['named_suppliers']:,}", f"{s['raw_supplier_names']:,}",
        f"£{s['median_line_gbp']:,.2f}", f"£{s['avg_line_gbp']:,.2f}",
        m(s["addressable_spend_gbp"]), p(s["addressable_share_pct"]), f"{s['addressable_suppliers']:,}",
        f"**{s['suppliers_for_80pct']}**", p(s["pct_suppliers_for_80pct"]), p(s["top10_share_pct"]),
        f"{s['tail_suppliers']:,}", p(s["tail_supplier_pct"]), p(s["tail_spend_pct"]), f"{s['one_off_suppliers']:,}",
        f"**{s['suppliers_3plus_units']}**", m(s["spend_3plus_units_gbp"]),
        f"{s['redacted_supplier_lines']:,}", p(s["redacted_supplier_line_pct"]), m(s["redacted_supplier_spend_gbp"]),
        f"{s['redacted_purpose_lines']:,}",
        f"{s['T01_groups']:,} groups", f"{s['T01_lines']:,}", m(s["T01_value_gbp"]),
        f"{s['T01a_groups']:,} groups", f"{s['T01a_lines']:,}", m(s["T01a_value_gbp"]),
        f"{s['T01b_groups']:,} groups", f"{s['T01b_lines']:,}", m(s["T01b_value_gbp"]),
        f"{s['T02_groups']:,} pairs", f"{s['T02_lines']:,} repeat lines", m(s["T02_value_gbp"]),
        f"{s['T03_groups']:,} groups", f"{s['T03_lines']:,}", m(s["T03_value_gbp"]),
        f"{s['T04_lines']:,}", m(s["T04_value_gbp"]),
        f"{s['threshold_lines_just_below']:,} below / {s['threshold_lines_just_above']:,} above",
        f"{s['benford_lines']:,} tested", f"{s['benford_mad']:.4f}",
        f"{s['QUEUE_lines']:,}", p(s["queue_line_pct"]), m(s["QUEUE_value_gbp"]),
        f"{s['queue_high']:,}", f"{s['queue_medium']:,}",
        "£1,940,998.07", "sep-25-11315", "£17,395.07",
    ]


def test_readme_numbers(summary):
    missing = [e for e in readme_expectations(summary) if e not in README]
    assert not missing, f"README figures not matching outputs: {missing}"


def test_readme_tables_match_csv():
    cat = pd.read_csv(TABLES / "kpi_spend_by_category.csv")
    for _, r in cat.iterrows():
        assert f"| {r['category']} |" in README and m(r["spend_gbp"]) in README and p(r["spend_share_pct"]) in README
    top = pd.read_csv(TABLES / "kpi_top25_addressable_suppliers.csv").head(10)
    for _, r in top.iterrows():
        assert f"| {r['spend_rank']} | {r['supplier_display']} | {r['lines']:,} | {m(r['spend_gbp'])} | {r['org_units']} |" in README
    b = pd.read_csv(TABLES / "benford_first_digit.csv")
    assert f"{100 * b.loc[0, 'observed_share']:.2f}%" in README and f"{100 * b.loc[0, 'expected_share']:.2f}%" in README


def test_brd_numbers(summary):
    for e in [m(summary["total_spend_gbp"]), f"{summary['rows']:,}", f"{summary['suppliers_for_80pct']}",
              f"{summary['QUEUE_lines']:,} lines; {summary['queue_high']:,} High / {summary['queue_medium']:,} Medium",
              f"{summary['T01b_groups']:,}", p(summary["redacted_supplier_line_pct"])]:
        assert e in BRD, e


# ---------- repository hygiene ----------

def test_charts_and_links():
    for link in re.findall(r"\]\(((?:outputs|docs)/[^)]+)\)", README):
        assert (ROOT / link).exists(), link
    for svg in (ROOT / "outputs" / "charts").glob("*.svg"):
        assert svg.read_text(encoding="utf-8").lstrip().startswith("<?xml")
    assert len(list((ROOT / "outputs" / "charts").glob("*.svg"))) == 5


def test_no_large_files_or_secrets():
    skip = {".venv", ".git", ".pytest_cache", "__pycache__"}
    pat = re.compile(r"(api[_-]?key|secret|password|token)\s*[:=]\s*['\"][A-Za-z0-9]{12,}", re.I)
    for f in ROOT.rglob("*"):
        if any(part in skip for part in f.parts) or not f.is_file():
            continue
        if f.suffix == ".duckdb" or (f.suffix == ".csv" and f.parent.name == "raw"):
            continue  # gitignored build/raw artefacts
        assert f.stat().st_size < 50 * 1024 * 1024, f
        if f.suffix in {".py", ".sql", ".md", ".txt", ".json", ".csv"}:
            assert not pat.search(f.read_text(encoding="utf-8", errors="ignore")), f
