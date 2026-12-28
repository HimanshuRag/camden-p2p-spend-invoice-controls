-- 03_control_tests.sql
-- Invoice-control exception tests (continuous controls monitoring style) on named suppliers.
-- Every flag is a CANDIDATE for review, not a confirmed error: the open extract has no invoice
-- number, PO number or invoice date, so legitimate multi-line invoices can look like duplicates.
-- Input : stg_spend, params   Output: ctl_* tables, exceptions_summary, review_queue, benford_first_digit

CREATE OR REPLACE TEMP VIEW named AS
SELECT * FROM stg_spend WHERE NOT is_redacted_supplier;

-- T01 Exact duplicate lines: same supplier key, amount, payment date, purpose and org unit
CREATE OR REPLACE TABLE ctl_t01_exact_dup_groups AS
SELECT supplier_key, amount_gbp, payment_date, purpose, org_unit,
       any_value(category) AS category, bool_or(recurring_schedule) AS recurring_schedule,
       COUNT(*) AS lines, (COUNT(*) - 1) * amount_gbp AS excess_value_gbp,
       list(line_id ORDER BY line_id) AS line_ids
FROM named
GROUP BY supplier_key, amount_gbp, payment_date, purpose, org_unit
HAVING COUNT(*) > 1;

-- T02 Near-duplicate: same supplier key and amount, paid again 1-N days later (non-recurring categories)
CREATE OR REPLACE TABLE ctl_t02_near_dup_pairs AS
SELECT a.line_id AS first_line_id, b.line_id AS repeat_line_id, a.supplier_key, a.amount_gbp,
       a.payment_date AS first_date, b.payment_date AS repeat_date,
       date_diff('day', a.payment_date, b.payment_date) AS days_apart,
       a.purpose AS first_purpose, b.purpose AS repeat_purpose, a.category
FROM named a
JOIN named b
  ON a.supplier_key = b.supplier_key
 AND a.amount_gbp = b.amount_gbp
 AND b.payment_date > a.payment_date
 AND b.payment_date <= a.payment_date + (SELECT near_dup_days FROM params) * INTERVAL 1 DAY
WHERE NOT a.recurring_schedule AND NOT b.recurring_schedule
  AND a.amount_gbp >= (SELECT min_review_gbp FROM params);

-- T03 Possible split payments: same supplier, unit and date; 2 to split_max_lines lines, every line
-- below the threshold, combined value at or above it (non-recurring categories). Larger same-day
-- batches look like payment-run batching of separate jobs and are excluded to keep the queue workable.
CREATE OR REPLACE TABLE ctl_t03_split_groups AS
SELECT supplier_key, org_unit, payment_date,
       COUNT(*) AS lines, SUM(amount_gbp) AS combined_gbp, MAX(amount_gbp) AS max_line_gbp,
       list(line_id ORDER BY line_id) AS line_ids
FROM named
WHERE NOT recurring_schedule
GROUP BY supplier_key, org_unit, payment_date
HAVING COUNT(*) BETWEEN 2 AND (SELECT split_max_lines FROM params)
   AND MAX(amount_gbp) < (SELECT split_threshold_gbp FROM params)
   AND SUM(amount_gbp) >= (SELECT split_threshold_gbp FROM params);

-- T04 Round-sum payments on addressable spend: >= 10,000 and an exact multiple of 1,000
CREATE OR REPLACE TABLE ctl_t04_round_sum AS
SELECT line_id, supplier_key, supplier_raw, amount_gbp, payment_date, purpose, org_unit, category
FROM named
WHERE addressable AND amount_gbp >= 10000 AND amount_gbp % 1000 = 0;

-- T05 Threshold clustering: addressable lines just below vs just above the split threshold (+/-10%)
CREATE OR REPLACE TABLE ctl_t05_threshold_band AS
SELECT
    COUNT(*) FILTER (WHERE amount_gbp >= 0.9 * (SELECT split_threshold_gbp FROM params) AND amount_gbp < (SELECT split_threshold_gbp FROM params)) AS lines_just_below,
    COUNT(*) FILTER (WHERE amount_gbp >= (SELECT split_threshold_gbp FROM params) AND amount_gbp < 1.1 * (SELECT split_threshold_gbp FROM params)) AS lines_just_above
FROM named
WHERE addressable;

-- T06 Benford first-digit test on lines >= 1,000 GBP (the 500 GBP publication floor would
-- otherwise distort digits 5-9). Mean absolute deviation (MAD) per Nigrini.
CREATE OR REPLACE TABLE benford_first_digit AS
WITH d AS (
    SELECT CAST(substr(CAST(CAST(floor(amount_gbp) AS BIGINT) AS VARCHAR), 1, 1) AS INTEGER) AS digit
    FROM stg_spend WHERE amount_gbp >= 1000
)
SELECT digit, COUNT(*) AS lines,
       COUNT(*) / SUM(COUNT(*)) OVER () AS observed_share,
       log10(1 + 1.0 / digit) AS expected_share,
       abs(COUNT(*) / SUM(COUNT(*)) OVER () - log10(1 + 1.0 / digit)) AS abs_dev
FROM d GROUP BY digit ORDER BY digit;

-- Line-level flags -> review queue (T01-T04; T05/T06 are population-level indicators)
CREATE OR REPLACE TABLE ctl_flags AS
SELECT DISTINCT unnest(line_ids) AS line_id, 'T01' AS test_id FROM ctl_t01_exact_dup_groups
WHERE NOT recurring_schedule AND amount_gbp >= (SELECT min_review_gbp FROM params)
UNION
SELECT repeat_line_id, 'T02' FROM ctl_t02_near_dup_pairs
UNION
SELECT unnest(line_ids), 'T03' FROM ctl_t03_split_groups
UNION
SELECT line_id, 'T04' FROM ctl_t04_round_sum;

CREATE OR REPLACE TABLE review_queue AS
SELECT s.line_id, s.payment_date, s.supplier_raw, s.supplier_key, s.amount_gbp, s.purpose, s.org_unit, s.category,
       string_agg(f.test_id, ',' ORDER BY f.test_id) AS tests,
       COUNT(*) AS test_count,
       CASE WHEN COUNT(*) >= 2 OR s.amount_gbp >= (SELECT high_value_gbp FROM params) THEN 'High' ELSE 'Medium' END AS priority
FROM ctl_flags f JOIN stg_spend s USING (line_id)
GROUP BY s.line_id, s.payment_date, s.supplier_raw, s.supplier_key, s.amount_gbp, s.purpose, s.org_unit, s.category
ORDER BY priority, amount_gbp DESC, line_id;

CREATE OR REPLACE TABLE exceptions_summary AS
SELECT 'T01' AS test_id, 'Exact duplicate lines - all named suppliers' AS test_name,
       COUNT(*) AS groups, SUM(lines) AS lines, SUM(lines - 1) AS excess_lines, SUM(excess_value_gbp) AS value_gbp
FROM ctl_t01_exact_dup_groups
UNION ALL
SELECT 'T01a', 'Exact duplicate lines - recurring-schedule categories (expected repeats)',
       COUNT(*), SUM(lines), SUM(lines - 1), SUM(excess_value_gbp)
FROM ctl_t01_exact_dup_groups WHERE recurring_schedule
UNION ALL
SELECT 'T01b', 'Exact duplicate lines - other categories, line >= min review value',
       COUNT(*), SUM(lines), SUM(lines - 1), SUM(excess_value_gbp)
FROM ctl_t01_exact_dup_groups WHERE NOT recurring_schedule AND amount_gbp >= (SELECT min_review_gbp FROM params)
UNION ALL
SELECT 'T02', 'Near-duplicate: same supplier and amount repaid within window',
       COUNT(*), COUNT(DISTINCT repeat_line_id), COUNT(DISTINCT repeat_line_id),
       (SELECT SUM(amount_gbp) FROM (SELECT DISTINCT repeat_line_id, amount_gbp FROM ctl_t02_near_dup_pairs))
FROM ctl_t02_near_dup_pairs
UNION ALL
SELECT 'T03', 'Possible split payments around threshold',
       COUNT(*), SUM(lines), NULL, SUM(combined_gbp)
FROM ctl_t03_split_groups
UNION ALL
SELECT 'T04', 'Round-sum payments >= 10,000 (addressable)',
       COUNT(*), COUNT(*), NULL, SUM(amount_gbp)
FROM ctl_t04_round_sum
UNION ALL
SELECT 'QUEUE', 'Review queue (distinct lines flagged by T01b-T04)',
       NULL, COUNT(*), NULL, SUM(amount_gbp)
FROM review_queue;
