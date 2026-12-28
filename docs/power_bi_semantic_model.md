# Power BI Semantic Model, DAX Measures and Dashboard Wireframe

Design for a Power BI report built on the pipeline outputs (or the same logic in Power Query / a SQL view). Figures quoted are from the FY2025/26 Camden extract.

## Star schema

```text
                 DimDate
                    |
DimSupplier --- FactPayment --- DimOrgUnit
                    |
               DimCategory (Purpose -> Category)
                    |
             FactException (line_id, test_id) --- DimTest
```

| Table | Grain | Key columns | Source |
|---|---|---|---|
| FactPayment | One payment line | line_id, date_key, supplier_key, org_unit, purpose, amount_gbp, is_redacted_supplier | `stg_spend` |
| FactException | One line per test flag | line_id, test_id | `ctl_flags` |
| FactQueueOutcome | One reviewed queue item | line_id, outcome, reviewer, reviewed_date | AP outcome list (SharePoint) |
| DimSupplier | Supplier key | supplier_key, supplier_display, raw_variants, is_tail, units_used | `kpi_supplier_spend`, `kpi_supplier_name_variants` |
| DimCategory | Purpose code | purpose, category, addressable, recurring_schedule | `purpose_category_map.csv` |
| DimOrgUnit | Organisational unit | org_unit, directorate, fund (GF/HRA) | `stg_spend` plus a lookup |
| DimDate | Day | date_key, month, financial_year, financial_month_no | Generated |
| DimTest | Control test | test_id, test_name, owner, queued | Control test catalogue |

Relationships: single direction from dimensions to facts; FactException to FactPayment on line_id (many-to-one). Row-level security on DimOrgUnit[directorate] for unit managers.

## DAX measure catalogue

```DAX
Total Spend = SUM ( FactPayment[amount_gbp] )

Payment Lines = COUNTROWS ( FactPayment )

Addressable Spend =
CALCULATE (
    [Total Spend],
    DimCategory[addressable] = TRUE (),
    FactPayment[is_redacted_supplier] = FALSE ()
)

Addressable Share = DIVIDE ( [Addressable Spend], [Total Spend] )

Unidentified Supplier Line % =
DIVIDE (
    CALCULATE ( [Payment Lines], FactPayment[is_redacted_supplier] = TRUE () ),
    [Payment Lines]
)

Supplier Rank =
RANKX ( ALLSELECTED ( DimSupplier[supplier_key] ), [Addressable Spend], , DESC, DENSE )

Cumulative Supplier Share =
VAR r = [Supplier Rank]
RETURN
    DIVIDE (
        CALCULATE (
            [Addressable Spend],
            FILTER ( ALLSELECTED ( DimSupplier[supplier_key] ), [Supplier Rank] <= r )
        ),
        CALCULATE ( [Addressable Spend], ALLSELECTED ( DimSupplier[supplier_key] ) )
    )

Suppliers for 80% =
COUNTROWS (
    FILTER (
        ADDCOLUMNS ( VALUES ( DimSupplier[supplier_key] ), "@cum", [Cumulative Supplier Share] ),
        [@cum] < 0.8
    )
) + 1

Tail Suppliers =
COUNTROWS (
    FILTER ( VALUES ( DimSupplier[supplier_key] ), [Addressable Spend] > 0 && [Addressable Spend] < 10000 )
)

Queue Lines = DISTINCTCOUNT ( FactException[line_id] )

Queue Value =
SUMX ( VALUES ( FactException[line_id] ), CALCULATE ( MAX ( FactPayment[amount_gbp] ) ) )

Queue Rate = DIVIDE ( [Queue Lines], [Payment Lines] )

Reviewed Items = COUNTROWS ( FactQueueOutcome )

False Positive Rate =
DIVIDE (
    CALCULATE ( [Reviewed Items], LEFT ( FactQueueOutcome[outcome], 10 ) = "Legitimate" ),
    [Reviewed Items]
)

Spend MoM % =
VAR prev = CALCULATE ( [Total Spend], DATEADD ( DimDate[date_key], -1, MONTH ) )
RETURN DIVIDE ( [Total Spend] - prev, prev )
```

Validation targets (FY2025/26): Total Spend £868.71m; Payment Lines 65,631; Addressable Spend £538.42m; Suppliers for 80% 211; Queue Lines 3,712.

Note: "Suppliers for 80%" counts suppliers whose cumulative share is below 80% and adds the one that crosses it, matching `kpi_pareto`. Ties in spend are broken by supplier key in SQL; RANKX DENSE can differ by one where two suppliers have identical spend.

## Dashboard wireframe (3 pages)

**Page 1 - Spend overview**
```text
+-----------+-----------+-----------+-----------+
| Total     | Lines     | Address-  | Unident.  |
| spend     |           | able %    | supplier% |
+-----------+-----------+-----------+-----------+
| Monthly spend column chart (FY)               |
+-----------------------+-----------------------+
| Spend by category bar | Spend by unit matrix  |
+-----------------------+-----------------------+
Slicers: financial month, directorate, category, addressable flag
```

**Page 2 - Supplier base**
```text
+-----------+-----------+-----------+-----------+
| Suppliers | for 80%   | Top-10 %  | Tail      |
+-----------+-----------+-----------+-----------+
| Pareto curve (cumulative share vs rank)       |
+-----------------------+-----------------------+
| Top 25 supplier table | Suppliers used by 3+  |
| (spend, units, cats)  | units (consolidation) |
+-----------------------+-----------------------+
```

**Page 3 - Invoice controls**
```text
+-----------+-----------+-----------+-----------+
| Queue     | High      | Queue     | False     |
| lines     | priority  | value     | positive %|
+-----------+-----------+-----------+-----------+
| Exceptions by test (bar) | Benford chart      |
+--------------------------+--------------------+
| Queue table: line, supplier, amount, tests,   |
| priority, owner, outcome (drill-through)      |
+-----------------------------------------------+
```
