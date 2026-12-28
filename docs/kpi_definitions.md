# KPI Definitions and Data Requirements

Scope: Camden Council payments over £500, FY2025/26. "Computed" means the KPI is calculated in this repository from the open extract; "Needs ERP data" means the KPI is part of the target P2P framework but needs fields the open extract does not contain.

## KPI tree

```text
P2P value and control
├── Spend visibility
│   ├── Total spend, lines, average and median line value            (computed)
│   ├── Addressable spend share                                      (computed)
│   └── Unidentified-supplier share (redacted or blank)              (computed)
├── Supplier base health
│   ├── Suppliers for 80% of addressable spend                       (computed)
│   ├── Top-10 supplier share                                        (computed)
│   ├── Tail suppliers and tail spend share                          (computed)
│   ├── One-off suppliers                                            (computed)
│   ├── Suppliers used by 3+ units                                   (computed)
│   └── Supplier master duplicates (keys with 2+ spellings)          (computed)
├── Invoice control
│   ├── Exception lines and value by test (T01-T06)                  (computed)
│   ├── Review queue rate (% of lines)                               (computed)
│   ├── Confirmed duplicate rate and value recovered                 (needs AP outcome data)
│   └── False-positive rate per test                                 (needs AP outcome data)
└── Process efficiency and compliance
    ├── PO coverage (% of spend with a PO)                           (needs ERP data)
    ├── First-time three-way match rate                              (needs ERP data)
    ├── Invoice cycle time (receipt to payment)                      (needs ERP data)
    └── Paid within 30 days (% of undisputed invoices)               (needs ERP data)
```

## Definitions

| KPI | Definition | Formula / logic | Grain | Source table | Status |
|---|---|---|---|---|---|
| Total spend | Sum of payment line amounts | `SUM(amount_gbp)` | Year, month, unit, category | `kpi_overall`, `kpi_spend_by_month` | Computed |
| Payment lines | Count of published lines | `COUNT(*)` | As above | `kpi_overall` | Computed |
| Median line value | Median amount per line | `MEDIAN(amount_gbp)` | Year | `kpi_overall` | Computed |
| Addressable spend | Third-party purchasing a category manager can influence | Spend where the category is addressable and the supplier is named. Excludes payroll/tax, statutory transfers, inter-public-body and pass-through payments, grants, redacted purposes and unidentified suppliers | Year | `kpi_pareto` | Computed |
| Addressable share | Addressable spend / total spend | % | Year | `pipeline_summary.json` | Computed |
| Unidentified-supplier share | Lines with a redacted or blank supplier / all lines | % of lines and £ | Year | `kpi_overall` | Computed |
| Suppliers for 80% | Smallest number of suppliers, ranked by addressable spend, whose cumulative share reaches 80% | rank where `cum_share >= 0.80` | Year | `kpi_supplier_spend` | Computed |
| Top-10 share | Addressable spend of the 10 largest suppliers / addressable spend | % | Year | `kpi_pareto` | Computed |
| Tail suppliers | Suppliers with addressable spend under the tail threshold (£10,000 a year) | count, % of suppliers, % of spend | Year | `kpi_pareto` | Computed |
| One-off suppliers | Suppliers with exactly one addressable line in the year | count | Year | `kpi_pareto` | Computed |
| Shared suppliers | Suppliers paid by 3+ organisational units | count, £ | Year | `kpi_pareto` | Computed |
| Supplier name variants | Supplier keys with 2+ raw spellings | count | Year | `kpi_supplier_name_variants` | Computed |
| Exception lines / value | Lines and £ flagged by each control test | see control test catalogue | Test, month | `exceptions_summary` | Computed |
| Review queue rate | Distinct lines in the review queue / all lines | % | Month | `review_queue` | Computed |
| Confirmed duplicate rate | Queue items confirmed as duplicates / queue items reviewed | % | Month, test | AP outcome log | Needs data |
| Value recovered | £ recovered from confirmed duplicates | £ | Month | AP outcome log | Needs data |
| False-positive rate | Queue items closed as legitimate / queue items reviewed | % | Test | AP outcome log | Needs data |
| PO coverage | Spend with a valid PO raised before the invoice date / total spend | % | Month, unit | ERP PO and invoice tables | Needs data |
| First-time match rate | Invoices matched to PO and goods receipt without manual intervention / invoices | % | Month | ERP AP module | Needs data |
| Invoice cycle time | Payment date - invoice received date | median days | Month | ERP AP module | Needs data |
| Paid within 30 days | Undisputed invoices paid within 30 days of receipt / undisputed invoices | % | Month | ERP AP module | Needs data |

## Data requirements (gap list)

| Ref | Field needed | Why | Unlocks |
|---|---|---|---|
| D-01 | Invoice number (supplier reference) | Separates true duplicates from multi-line invoices | T01/T02 precision, confirmed duplicate rate |
| D-02 | Internal document / payment run ID | Groups lines into one payment | T03 precision |
| D-03 | PO number and PO date | Tests for retrospective POs and no-PO spend | PO coverage |
| D-04 | Invoice received date | Payment timeliness | Cycle time, paid within 30 days |
| D-05 | Supplier ID (vendor master key) | Removes reliance on name normalisation | Supplier KPIs, master-data duplicates |
| D-06 | Approver ID and approval limit | Segregation of duties and limit tests | New control tests |
| D-07 | One redaction token, no blank names | Reliable filtering and counts | Unidentified-supplier share |
