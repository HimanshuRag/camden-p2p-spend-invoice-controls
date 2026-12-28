-- 01_staging_dq.sql
-- Stage the raw Camden spend extract into typed columns and run data-quality checks.
-- Input : raw_spend (all VARCHAR, loaded by scripts/run_pipeline.py), purpose_map, params
-- Output: stg_spend, dq_checks

CREATE OR REPLACE TABLE stg_spend AS
WITH typed AS (
    SELECT
        unique_identifier                                   AS line_id,
        CAST(payment_date AS TIMESTAMP)::DATE               AS payment_date,
        financial_year,
        trim(beneficiary_name)                              AS supplier_raw,
        trim(purpose)                                       AS purpose,
        trim(organisational_unit)                           AS org_unit,
        CAST(amount_gbp AS DECIMAL(14, 2))                  AS amount_gbp,
        CAST(irrecoverable_vat_amount_gbp AS DECIMAL(14, 2)) AS irrecoverable_vat_gbp
    FROM raw_spend
)
SELECT
    t.*,
    -- Unidentified supplier = redacted token (any spelling) or blank name; excluded from supplier analytics
    coalesce(upper(t.supplier_raw) LIKE '%REDACTED%', TRUE) AS is_redacted_supplier,
    upper(t.purpose) = 'REDACTED'                           AS is_redacted_purpose,
    -- Supplier key: upper case, '&' -> AND, punctuation removed, legal-form suffixes and leading THE removed
    trim(regexp_replace(
        regexp_replace(
            regexp_replace(
                regexp_replace(upper(replace(t.supplier_raw, '&', ' AND ')), '[^A-Z0-9 ]', ' ', 'g'),
                '\b(LIMITED|LTD|PLC|LLP|CIC|INC|CO|COMPANY)\b', ' ', 'g'),
            '^\s*THE\s+', '', 'g'),
        '\s+', ' ', 'g'))                                  AS supplier_key,
    m.category,
    m.recurring_schedule,
    m.addressable
FROM typed t
LEFT JOIN purpose_map m ON m.purpose = t.purpose;

CREATE OR REPLACE TABLE dq_checks AS
SELECT 1 AS check_no, 'Rows loaded' AS check_name, COUNT(*)::DOUBLE AS result, 'Matches source row count' AS expectation FROM stg_spend
UNION ALL SELECT 2, 'Duplicate line_id (unique_identifier)', (COUNT(*) - COUNT(DISTINCT line_id))::DOUBLE, '0' FROM stg_spend
UNION ALL SELECT 3, 'Rows outside financial year 2025/26 dates', COUNT(*) FILTER (WHERE payment_date < DATE '2025-04-01' OR payment_date > DATE '2026-03-31')::DOUBLE, '0' FROM stg_spend
UNION ALL SELECT 4, 'Rows with null date, supplier, purpose, unit or amount', COUNT(*) FILTER (WHERE payment_date IS NULL OR supplier_raw IS NULL OR purpose IS NULL OR org_unit IS NULL OR amount_gbp IS NULL)::DOUBLE, '0' FROM stg_spend
UNION ALL SELECT 5, 'Rows below 500 GBP (dataset is spend over 500)', COUNT(*) FILTER (WHERE amount_gbp < 500)::DOUBLE, '0' FROM stg_spend
UNION ALL SELECT 6, 'Negative amounts (credit notes / reversals)', COUNT(*) FILTER (WHERE amount_gbp < 0)::DOUBLE, 'Informational' FROM stg_spend
UNION ALL SELECT 7, 'Rows with non-zero irrecoverable VAT', COUNT(*) FILTER (WHERE irrecoverable_vat_gbp <> 0)::DOUBLE, 'Informational (field populated?)' FROM stg_spend
UNION ALL SELECT 8, 'Weekend payment dates', COUNT(*) FILTER (WHERE dayofweek(payment_date) IN (0, 6))::DOUBLE, '0' FROM stg_spend
UNION ALL SELECT 9, 'Rows with redacted or blank supplier name', COUNT(*) FILTER (WHERE is_redacted_supplier)::DOUBLE, 'Informational' FROM stg_spend
UNION ALL SELECT 10, 'Distinct redaction tokens in supplier name', COUNT(DISTINCT supplier_raw) FILTER (WHERE is_redacted_supplier)::DOUBLE, '1 (one standard token)' FROM stg_spend
UNION ALL SELECT 11, 'Rows with redacted purpose', COUNT(*) FILTER (WHERE is_redacted_purpose)::DOUBLE, 'Informational' FROM stg_spend
UNION ALL SELECT 12, 'Purposes not mapped to a spend category', COUNT(*) FILTER (WHERE category IS NULL)::DOUBLE, '0' FROM stg_spend
UNION ALL SELECT 14, 'Rows with blank supplier name', COUNT(*) FILTER (WHERE supplier_raw IS NULL OR supplier_raw = '')::DOUBLE, '0' FROM stg_spend
UNION ALL SELECT 13, 'Purposes mapped to Other / unclassified', COUNT(*) FILTER (WHERE category = 'Other / unclassified')::DOUBLE, 'Low' FROM stg_spend;
