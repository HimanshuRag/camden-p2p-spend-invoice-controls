-- 02_spend_cube.sql
-- Spend cube, addressable-spend Pareto, tail spend and supplier-relationship fragmentation.
-- Input : stg_spend, params   Output: kpi_* tables

CREATE OR REPLACE TABLE kpi_overall AS
SELECT
    COUNT(*)                                                             AS lines,
    SUM(amount_gbp)                                                      AS total_spend_gbp,
    COUNT(DISTINCT supplier_key) FILTER (WHERE NOT is_redacted_supplier) AS named_suppliers,
    COUNT(DISTINCT supplier_raw) FILTER (WHERE NOT is_redacted_supplier) AS raw_supplier_names,
    COUNT(DISTINCT purpose)                                              AS purposes,
    COUNT(DISTINCT org_unit)                                             AS org_units,
    ROUND(AVG(amount_gbp), 2)                                            AS avg_line_gbp,
    MEDIAN(amount_gbp)                                                   AS median_line_gbp,
    SUM(amount_gbp) FILTER (WHERE is_redacted_supplier)                  AS redacted_supplier_spend_gbp,
    COUNT(*) FILTER (WHERE is_redacted_supplier)                         AS redacted_supplier_lines,
    SUM(amount_gbp) FILTER (WHERE addressable AND NOT is_redacted_supplier) AS addressable_named_spend_gbp,
    COUNT(*) FILTER (WHERE addressable AND NOT is_redacted_supplier)     AS addressable_named_lines
FROM stg_spend;

CREATE OR REPLACE TABLE kpi_spend_by_month AS
SELECT date_trunc('month', payment_date)::DATE AS month,
       COUNT(*) AS lines, SUM(amount_gbp) AS spend_gbp
FROM stg_spend GROUP BY 1 ORDER BY 1;

CREATE OR REPLACE TABLE kpi_spend_by_category AS
SELECT category, addressable, recurring_schedule,
       COUNT(*) AS lines, SUM(amount_gbp) AS spend_gbp,
       ROUND(100.0 * SUM(amount_gbp) / SUM(SUM(amount_gbp)) OVER (), 2) AS spend_share_pct,
       COUNT(DISTINCT supplier_key) FILTER (WHERE NOT is_redacted_supplier) AS named_suppliers
FROM stg_spend GROUP BY ALL ORDER BY spend_gbp DESC;

CREATE OR REPLACE TABLE kpi_spend_by_org_unit AS
SELECT org_unit, COUNT(*) AS lines, SUM(amount_gbp) AS spend_gbp,
       ROUND(100.0 * SUM(amount_gbp) / SUM(SUM(amount_gbp)) OVER (), 2) AS spend_share_pct
FROM stg_spend GROUP BY 1 ORDER BY spend_gbp DESC;

-- Addressable spend = third-party purchasing a category manager could influence:
-- excludes payroll/tax/statutory, inter-governmental transfers, grants, and redacted suppliers.
CREATE OR REPLACE TABLE kpi_supplier_spend AS
WITH s AS (
    SELECT supplier_key,
           any_value(supplier_raw ORDER BY amount_gbp DESC) AS supplier_display,
           COUNT(*) AS lines, SUM(amount_gbp) AS spend_gbp,
           COUNT(DISTINCT org_unit) AS org_units,
           COUNT(DISTINCT category) AS categories
    FROM stg_spend
    WHERE addressable AND NOT is_redacted_supplier
    GROUP BY 1
)
SELECT *,
       ROW_NUMBER() OVER (ORDER BY spend_gbp DESC, supplier_key) AS spend_rank,
       SUM(spend_gbp) OVER (ORDER BY spend_gbp DESC, supplier_key ROWS UNBOUNDED PRECEDING)
           / SUM(spend_gbp) OVER () AS cum_share
FROM s ORDER BY spend_rank;

CREATE OR REPLACE TABLE kpi_pareto AS
SELECT
    COUNT(*)                                                                AS addressable_suppliers,
    SUM(spend_gbp)                                                          AS addressable_spend_gbp,
    MIN(spend_rank) FILTER (WHERE cum_share >= 0.80)                        AS suppliers_for_80pct,
    ROUND(100.0 * MIN(spend_rank) FILTER (WHERE cum_share >= 0.80) / COUNT(*), 2) AS pct_suppliers_for_80pct,
    ROUND(100.0 * SUM(spend_gbp) FILTER (WHERE spend_rank <= 10) / SUM(spend_gbp), 2) AS top10_share_pct,
    COUNT(*) FILTER (WHERE spend_gbp < (SELECT tail_spend_gbp FROM params)) AS tail_suppliers,
    ROUND(100.0 * COUNT(*) FILTER (WHERE spend_gbp < (SELECT tail_spend_gbp FROM params)) / COUNT(*), 2) AS tail_supplier_pct,
    ROUND(100.0 * SUM(spend_gbp) FILTER (WHERE spend_gbp < (SELECT tail_spend_gbp FROM params)) / SUM(spend_gbp), 2) AS tail_spend_pct,
    COUNT(*) FILTER (WHERE lines = 1)                                       AS one_off_suppliers,
    COUNT(*) FILTER (WHERE org_units >= 3)                                  AS suppliers_3plus_units,
    SUM(spend_gbp) FILTER (WHERE org_units >= 3)                            AS spend_3plus_units_gbp
FROM kpi_supplier_spend;

CREATE OR REPLACE TABLE kpi_supplier_name_variants AS
SELECT supplier_key, COUNT(DISTINCT supplier_raw) AS raw_variants,
       string_agg(DISTINCT supplier_raw, ' | ' ORDER BY supplier_raw) AS variants,
       COUNT(*) AS lines, SUM(amount_gbp) AS spend_gbp
FROM stg_spend WHERE NOT is_redacted_supplier
GROUP BY 1 HAVING COUNT(DISTINCT supplier_raw) > 1
ORDER BY spend_gbp DESC;
