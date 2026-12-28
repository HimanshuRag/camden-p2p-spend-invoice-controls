# Control Test Catalogue

Population: named-supplier payment lines (redacted or blank supplier names excluded because they cannot be matched), Camden Council FY2025/26. Parameters live in `PARAMS` in `scripts/run_pipeline.py` and are **illustrative**: confirm them against the council's Contract Standing Orders and AP policy before use.

| Parameter | Value | Used by |
|---|---:|---|
| `min_review_gbp` | 1,000 | T01b, T02 |
| `high_value_gbp` | 10,000 | Queue priority |
| `near_dup_days` | 14 | T02 |
| `split_threshold_gbp` | 30,000 | T03, T05 |
| `split_max_lines` | 5 | T03 |
| `tail_spend_gbp` | 10,000 | Tail-spend KPI |

| ID | Control objective | Test logic | Main false-positive causes | Owner | Frequency | Queued |
|---|---|---|---|---|---|---|
| T01 | Prevent paying the same invoice twice | Group by supplier key, amount, payment date, purpose and unit; flag groups with 2+ lines. T01a = recurring-schedule categories (reported, not queued); T01b = other categories with line ≥ `min_review_gbp` (queued) | One invoice split into identical lines; several clients on one care rate; contract instalments released together | AP team lead | Each payment run | T01b |
| T02 | Catch duplicates paid on different days | Same supplier key and amount, second payment 1 to `near_dup_days` days after the first, both in non-recurring categories, amount ≥ `min_review_gbp` | Fixed-price monthly services; standard call-out charges | AP team lead | Weekly | Yes (the repeat line) |
| T03 | Detect orders split to stay under an approval or procurement threshold | Same supplier key, unit and date; 2 to `split_max_lines` lines in non-recurring categories; every line < `split_threshold_gbp`; total ≥ threshold | Several separate jobs paid in one run | Procurement compliance | Monthly | Yes |
| T04 | Flag estimates, advances or manual payments | Addressable line ≥ £10,000 and an exact multiple of £1,000 | Agreed fixed fees, deposits, rent | AP team lead | Monthly | Yes |
| T05 | Detect bunching just under a threshold | Count addressable lines in [0.9T, T) and [T, 1.1T) for T = `split_threshold_gbp` | Natural fall in counts as values rise | Procurement compliance | Quarterly | No (indicator) |
| T06 | Population-level anomaly screen | Benford first-digit distribution of lines ≥ £1,000 (avoids the £500 publication floor); mean absolute deviation, Nigrini limits 0.006 / 0.012 / 0.015 | Amount distributions that are not scale-invariant (many small fixed-rate payments) | Internal audit | Annual | No (indicator) |

## Review queue

- A line enters the queue if flagged by T01b, T02, T03 or T04.
- **High:** flagged by 2+ tests, or amount ≥ `high_value_gbp`. **Medium:** everything else.
- Each queue item gets an outcome: *Confirmed duplicate - recovery raised*, *Legitimate - multi-line invoice*, *Legitimate - recurring rate*, *Legitimate - other (comment)*. Outcomes feed the false-positive rate per test, used to tune parameters after three cycles.
