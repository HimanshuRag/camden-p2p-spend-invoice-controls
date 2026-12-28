#!/usr/bin/env python3
"""Reproducible pipeline: Camden P2P spend analytics and invoice-control exception tests.

Steps
  1. Load data/raw/camden_spend_fy2025_26.csv.gz (run scripts/download_data.py if missing).
  2. Build the purpose -> spend-category reference map (data/reference/purpose_category_map.csv).
  3. Run sql/01_staging_dq.sql, sql/02_spend_cube.sql, sql/03_control_tests.sql in DuckDB.
  4. Export tables to outputs/tables/ and a machine-readable outputs/tables/pipeline_summary.json.
  5. Render five SVG charts to outputs/charts/.

Usage:  python scripts/run_pipeline.py
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "camden_spend_fy2025_26.csv.gz"
MAP_PATH = ROOT / "data" / "reference" / "purpose_category_map.csv"
DB_PATH = ROOT / "outputs" / "camden_p2p.duckdb"
TABLES = ROOT / "outputs" / "tables"
CHARTS = ROOT / "outputs" / "charts"
EXPECTED_ROWS = 65631

# Control parameters (illustrative, configurable; confirm against the council's Contract Standing Orders)
PARAMS = {
    "min_review_gbp": 1000,        # lines below this are not queued for duplicate review
    "high_value_gbp": 10000,       # queue priority High at or above this value
    "near_dup_days": 14,           # T02 window
    "split_threshold_gbp": 30000,  # T03/T05 threshold
    "split_max_lines": 5,          # T03 maximum same-day lines treated as a possible split
    "tail_spend_gbp": 10000,       # supplier annual spend below this = tail
}

# Ordered rules: first match wins. (regex on purpose, category, recurring_schedule, addressable)
# recurring_schedule = payments that legitimately repeat with identical amounts (per-client care
# packages, rents, payroll deductions, school fees), so exact repeats are expected there.
# addressable = third-party purchasing a category manager could influence.
RULES: list[tuple[str, str, bool, bool]] = [
    (r"^REDACTED$", "Redacted purpose", False, False),
    (r"PAYE|Payroll|Employees Contribution", "Payroll, tax and pension deductions", True, False),
    (r"^Levies|Joint Authorities|Business Rates|Business Improvement District|Other Creditors|Payment to Gov|Sundry Control|"
     r"Income|Receipts in Advance|Internal Recharges|Recharges SLA|Unallocated|Benefits|Custodian",
     "Statutory, levies and financial transfers", False, False),
    (r"Payment to Health|Payment to Other Local|CCG Contracts|^Schools|Third Party Payment Not Government|Pharmacy",
     "Inter-public-body and pass-through payments", False, False),
    (r"Grant|Contributions", "Grants and contributions", False, False),
    (r"School Fees|Schools Transfer", "Education placements and school payments", True, True),
    (r"Long Term|Short Term|Respite|Community Support|Foster|Direct Payment|Day Services|Secure Placements|Childminding|"
     r"Client Allowances|Client Support|Client Expenses|After Care|Aftercare|Looked After|Residence Orders|Family Assessments|"
     r"NHS Funded|Voids Social Care|Deprivation|Fairer Charging",
     "Social care placements and packages", True, True),
    (r"^Capital|Major Repairs|External Works|Property Refurb|Property Improvement|Asbestos|Fire Safety Works|Damp|Disrepair|"
     r"Property Alteration", "Capital works and construction", False, True),
    (r"Repairs|Maintenance|Electrical Testing|Health and Safety Works|ASB|Pest Control|Tree Works|Fixtures",
     "Repairs and building maintenance", False, True),
    (r"Rents Payable|Service Charges|Property|Premises Hire|Private Sector Landlords|Rent Allowances",
     "Property, rents and service charges", True, True),
    (r"^Electricity$|^Gas$|Water and Sewerage", "Energy and utilities", False, True),
    (r"Consultancy|Professional Services|Legal|Audit Fees|Actuarial|Advisors|Debt Collection|Translators|Consultation|"
     r"Company Administration|Disclosure Barring", "Professional services", False, True),
    (r"ICT|Internet|Telephone|Mobile Phone", "ICT and telecoms", False, True),
    (r"Insurance|Insured", "Insurance", False, True),
    (r"Staff|Training|Recruitment|Occupational Health|Conference|Membership|Exam Fees", "Workforce, training and subscriptions", False, True),
    (r"Cleaning|Catering|Security|Facilities|Refuse|Recycling|Removal|Storage|Postage|Printing|Photocopying|Stationery|"
     r"Vehicle|Transport|Highway|Cremation|Equipment|Clothes|Books|Advertising|Events|Relocation|Hire|Materials|Travel|Parking",
     "Facilities, fleet and operational supplies", False, True),
]
OTHER = ("Other / unclassified", False, True)


def classify(purpose: str) -> tuple[str, bool, bool]:
    for pattern, cat, rec, addr in RULES:
        if re.search(pattern, purpose, flags=re.IGNORECASE):
            return cat, rec, addr
    return OTHER


def build_purpose_map(purposes: list[str]) -> pd.DataFrame:
    rows = [(p, *classify(p)) for p in sorted(set(purposes))]
    df = pd.DataFrame(rows, columns=["purpose", "category", "recurring_schedule", "addressable"])
    MAP_PATH.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(MAP_PATH, index=False)
    return df


def run_sql(con: duckdb.DuckDBPyConnection, name: str) -> None:
    """Execute a SQL file statement by statement so a failure names the statement."""
    text = (ROOT / "sql" / name).read_text(encoding="utf-8")
    for stmt in [s.strip() for s in text.split(";\n") if s.strip()]:
        if all(line.strip().startswith("--") or not line.strip() for line in stmt.splitlines()):
            continue
        try:
            con.execute(stmt).fetchall()
        except Exception as exc:  # pragma: no cover - surfaced to the user
            head = next(line for line in stmt.splitlines() if line.strip() and not line.strip().startswith("--"))
            raise RuntimeError(f"{name}: failed at '{head[:80]}': {exc}") from exc


def charts(con: duckdb.DuckDBPyConnection) -> None:
    CHARTS.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({"font.size": 9, "svg.fonttype": "none", "axes.spines.top": False, "axes.spines.right": False})
    src = "Source: Camden Council Spend Over 500 GBP, FY2025/26 (OGL v3)"

    m = con.sql("SELECT * FROM kpi_spend_by_month").df()
    fig, ax = plt.subplots(figsize=(8, 3.6))
    ax.bar(m["month"].dt.strftime("%b %y"), m["spend_gbp"].astype(float) / 1e6, color="#2b6cb0")
    ax.set_ylabel("Spend (GBP m)")
    ax.set_title("Monthly spend over 500 GBP, FY2025/26")
    ax.tick_params(axis="x", rotation=45)
    fig.text(0.01, 0.01, src, fontsize=7, color="#555")
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(CHARTS / "01_monthly_spend.svg", bbox_inches="tight")
    plt.close(fig)

    c = con.sql("SELECT category, spend_gbp FROM kpi_spend_by_category ORDER BY spend_gbp").df()
    fig, ax = plt.subplots(figsize=(9, 5))
    ax.barh(c["category"], c["spend_gbp"].astype(float) / 1e6, color="#2f855a")
    ax.set_xlabel("Spend (GBP m)")
    ax.set_title("Spend by category (purpose mapped to category)")
    fig.text(0.01, 0.01, src, fontsize=7, color="#555")
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(CHARTS / "02_spend_by_category.svg", bbox_inches="tight")
    plt.close(fig)

    s = con.sql("SELECT spend_rank, cum_share FROM kpi_supplier_spend ORDER BY spend_rank").df()
    p = con.sql("SELECT * FROM kpi_pareto").df().iloc[0]
    fig, ax = plt.subplots(figsize=(7, 4))
    ax.plot(s["spend_rank"] / len(s) * 100, s["cum_share"] * 100, color="#6b46c1")
    ax.axhline(80, ls="--", color="#999", lw=0.8)
    ax.axvline(float(p["pct_suppliers_for_80pct"]), ls="--", color="#999", lw=0.8)
    ax.set_xlabel("% of named addressable suppliers (ranked by spend)")
    ax.set_ylabel("Cumulative % of addressable spend")
    ax.set_title(f"Supplier Pareto: {int(p['suppliers_for_80pct'])} of {int(p['addressable_suppliers']):,} suppliers = 80% of addressable spend")
    fig.text(0.01, 0.01, src, fontsize=7, color="#555")
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(CHARTS / "03_supplier_pareto.svg", bbox_inches="tight")
    plt.close(fig)

    b = con.sql("SELECT * FROM benford_first_digit").df()
    fig, ax = plt.subplots(figsize=(7, 3.8))
    ax.bar(b["digit"], b["observed_share"] * 100, color="#dd6b20", label="Observed")
    ax.plot(b["digit"], b["expected_share"] * 100, "o-", color="#1a202c", label="Benford expected")
    ax.set_xticks(range(1, 10))
    ax.set_xlabel("First digit of payment amount (lines >= 1,000 GBP)")
    ax.set_ylabel("% of lines")
    ax.set_title("Benford first-digit test")
    ax.legend(frameon=False)
    fig.text(0.01, 0.01, src, fontsize=7, color="#555")
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(CHARTS / "04_benford_first_digit.svg", bbox_inches="tight")
    plt.close(fig)

    e = con.sql("SELECT test_id, lines, value_gbp FROM exceptions_summary WHERE test_id IN ('T01a','T01b','T02','T03','T04') ORDER BY test_id DESC").df()
    short = {
        "T01a": "T01a Exact duplicates, recurring (not queued)",
        "T01b": "T01b Exact duplicates, other (queued)",
        "T02": "T02 Near-duplicates within 14 days",
        "T03": "T03 Possible split payments",
        "T04": "T04 Round-sum payments",
    }
    fig, ax = plt.subplots(figsize=(8, 3.6))
    ax.barh(e["test_id"].map(short), e["lines"].astype(float), color="#c53030")
    for i, (n, v) in enumerate(zip(e["lines"], e["value_gbp"])):
        ax.text(float(n), i, f"  {int(n):,} lines / GBP {float(v) / 1e6:.2f}m", va="center", fontsize=7)
    ax.set_xlabel("Lines flagged")
    ax.set_title("Exception tests: lines flagged (candidates for review, not confirmed errors)")
    ax.set_xlim(0, float(e["lines"].max()) * 1.45)
    fig.text(0.01, 0.01, src, fontsize=7, color="#555")
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    fig.savefig(CHARTS / "05_exception_tests.svg", bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    if not RAW.exists():
        sys.exit(f"Missing {RAW.relative_to(ROOT)} - run: python scripts/download_data.py")
    TABLES.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        DB_PATH.unlink()
    con = duckdb.connect(str(DB_PATH))
    con.execute("CREATE TABLE raw_spend AS SELECT * FROM read_csv(?, header=true, all_varchar=true)", [str(RAW)])
    n = con.execute("SELECT COUNT(*) FROM raw_spend").fetchall()[0][0]
    if n != EXPECTED_ROWS:
        print(f"WARNING: expected {EXPECTED_ROWS} rows, found {n} (source may have been revised)")
    pmap = build_purpose_map([r[0].strip() for r in con.sql("SELECT DISTINCT purpose FROM raw_spend").fetchall()])
    con.register("pmap_df", pmap)
    con.execute("CREATE TABLE purpose_map AS SELECT * FROM pmap_df")
    con.execute("CREATE TABLE params AS SELECT " + ", ".join(f"{v} AS {k}" for k, v in PARAMS.items()))

    for f in ["01_staging_dq.sql", "02_spend_cube.sql", "03_control_tests.sql"]:
        run_sql(con, f)

    exports = {
        "dq_checks": "SELECT * FROM dq_checks ORDER BY check_no",
        "kpi_overall": "SELECT * FROM kpi_overall",
        "kpi_spend_by_month": "SELECT * FROM kpi_spend_by_month",
        "kpi_spend_by_category": "SELECT * FROM kpi_spend_by_category",
        "kpi_spend_by_org_unit": "SELECT * FROM kpi_spend_by_org_unit",
        "kpi_pareto": "SELECT * FROM kpi_pareto",
        "kpi_top25_addressable_suppliers": "SELECT spend_rank, supplier_display, lines, spend_gbp, org_units, categories, round(cum_share, 4) AS cum_share FROM kpi_supplier_spend WHERE spend_rank <= 25",
        "kpi_supplier_name_variants": "SELECT * FROM kpi_supplier_name_variants",
        "benford_first_digit": "SELECT * FROM benford_first_digit",
        "exceptions_summary": "SELECT * FROM exceptions_summary",
        "ctl_t05_threshold_band": "SELECT * FROM ctl_t05_threshold_band",
        "review_queue": "SELECT * FROM review_queue",
    }
    for name, sql in exports.items():
        con.sql(sql).df().to_csv(TABLES / f"{name}.csv", index=False)

    def one(sql: str):
        return con.execute(sql).fetchall()[0][0]

    ov = con.sql("SELECT * FROM kpi_overall").df().iloc[0]
    pa = con.sql("SELECT * FROM kpi_pareto").df().iloc[0]
    ex = con.sql("SELECT * FROM exceptions_summary").df().set_index("test_id")
    tb = con.sql("SELECT * FROM ctl_t05_threshold_band").df().iloc[0]
    summary = {
        "rows": int(ov.lines),
        "total_spend_gbp": round(float(ov.total_spend_gbp), 2),
        "named_suppliers": int(ov.named_suppliers),
        "raw_supplier_names": int(ov.raw_supplier_names),
        "supplier_keys_with_variants": int(one("SELECT COUNT(*) FROM kpi_supplier_name_variants")),
        "purposes": int(ov.purposes),
        "org_units": int(ov.org_units),
        "avg_line_gbp": round(float(ov.avg_line_gbp), 2),
        "median_line_gbp": round(float(ov.median_line_gbp), 2),
        "redacted_supplier_lines": int(ov.redacted_supplier_lines),
        "redacted_supplier_spend_gbp": round(float(ov.redacted_supplier_spend_gbp), 2),
        "redacted_supplier_line_pct": round(100 * float(ov.redacted_supplier_lines) / float(ov.lines), 2),
        "redaction_tokens": int(one("SELECT result FROM dq_checks WHERE check_no = 10")),
        "blank_supplier_lines": int(one("SELECT result FROM dq_checks WHERE check_no = 14")),
        "redacted_purpose_lines": int(one("SELECT result FROM dq_checks WHERE check_no = 11")),
        "other_unclassified_lines": int(one("SELECT result FROM dq_checks WHERE check_no = 13")),
        "unmapped_lines": int(one("SELECT result FROM dq_checks WHERE check_no = 12")),
        "nonzero_irrecoverable_vat_lines": int(one("SELECT result FROM dq_checks WHERE check_no = 7")),
        "addressable_spend_gbp": round(float(pa.addressable_spend_gbp), 2),
        "addressable_share_pct": round(100 * float(pa.addressable_spend_gbp) / float(ov.total_spend_gbp), 2),
        "addressable_suppliers": int(pa.addressable_suppliers),
        "suppliers_for_80pct": int(pa.suppliers_for_80pct),
        "pct_suppliers_for_80pct": float(pa.pct_suppliers_for_80pct),
        "top10_share_pct": float(pa.top10_share_pct),
        "tail_suppliers": int(pa.tail_suppliers),
        "tail_supplier_pct": float(pa.tail_supplier_pct),
        "tail_spend_pct": float(pa.tail_spend_pct),
        "one_off_suppliers": int(pa.one_off_suppliers),
        "suppliers_3plus_units": int(pa.suppliers_3plus_units),
        "spend_3plus_units_gbp": round(float(pa.spend_3plus_units_gbp), 2),
        "benford_mad": round(float(one("SELECT AVG(abs_dev) FROM benford_first_digit")), 5),
        "benford_lines": int(one("SELECT SUM(lines) FROM benford_first_digit")),
        "threshold_lines_just_below": int(tb.lines_just_below),
        "threshold_lines_just_above": int(tb.lines_just_above),
        "params": PARAMS,
    }
    for t in ex.index:
        row = ex.loc[t]
        summary[f"{t}_lines"] = int(row["lines"])
        summary[f"{t}_value_gbp"] = round(float(row["value_gbp"]), 2)
        if pd.notna(row["groups"]):
            summary[f"{t}_groups"] = int(row["groups"])
        if pd.notna(row["excess_lines"]):
            summary[f"{t}_excess_lines"] = int(row["excess_lines"])
    summary["queue_high"] = int(one("SELECT COUNT(*) FROM review_queue WHERE priority = 'High'"))
    summary["queue_medium"] = int(one("SELECT COUNT(*) FROM review_queue WHERE priority = 'Medium'"))
    summary["queue_line_pct"] = round(100 * summary["QUEUE_lines"] / summary["rows"], 2)
    (TABLES / "pipeline_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    charts(con)
    con.close()
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
