# Power Automate Flow Design: Invoice-Control Exception Routing

Illustrative design for a cloud flow that routes the monthly review queue to AP officers and tracks outcomes. Names of lists, mailboxes and roles are placeholders.

## Trigger and inputs

| Item | Design |
|---|---|
| Trigger | When a file is created in SharePoint folder `Finance/P2P-Controls/Runs/` (the pipeline writes `review_queue.csv` and `pipeline_summary.json` there) |
| Inputs | `review_queue.csv` (line_id, payment_date, supplier, amount, purpose, unit, category, tests, priority); `pipeline_summary.json`; `dq_checks.csv` |
| Lookup | SharePoint list `AP Owners` (category -> AP officer, backup officer) |
| Output | SharePoint list `Control Exceptions` (one item per queue line) |

## Flow steps

1. **Trigger** on new run folder.
2. **Get file content** for `pipeline_summary.json`; **Parse JSON**.
3. **Condition - DQ gate:** if `unmapped_lines > 0` or the row count differs from the expected month count by more than 5%, post to the Finance BI Teams channel, email the BI owner and **terminate** with status *Failed - DQ*.
4. **Get file content** for `review_queue.csv`; parse rows (Office Script or a *Select* over split lines).
5. **Apply to each** row (concurrency 10):
   - *Get items* from `Control Exceptions` where `line_id` equals the row's line_id. If one exists, skip it (no duplicate tasks across reruns).
   - *Get items* from `AP Owners` for the row's category; fall back to the AP team lead.
   - *Create item* in `Control Exceptions` with status *Open*, owner and due date (High: +5 working days, Medium: +10).
6. **High-priority digest:** filter High rows; send one Teams adaptive card per owner listing their items with an *Open list* button (one card per owner, not one per line).
7. **Run log:** create an item in `Control Runs` with run date, input file name, parameter version, queue lines, High count and DQ status.

## Escalation (separate scheduled flow, daily 08:00)

| Condition | Action |
|---|---|
| High item open past its due date | Teams message to owner; copy AP team lead |
| High item open 5 working days past due | Email AP team lead and Head of Finance Operations |
| Item closed as *Confirmed duplicate* | Create a task in `Recoveries` list; notify the AP recovery officer |

## Outcome capture

`Control Exceptions` columns: line_id, supplier, amount, tests, priority, owner, due_date, status (Open / In review / Closed), outcome (Confirmed duplicate - recovery raised / Legitimate - multi-line invoice / Legitimate - recurring rate / Legitimate - other), reviewer, reviewed_date, comment. Power BI reads this list as `FactQueueOutcome` to calculate the false-positive rate per test.

## Error handling and governance

- *Configure run after* on the Apply-to-each scope: on failure, post the run ID and failed row count to the BI channel.
- Service account with access only to the P2P-Controls site; no personal data beyond what is in the published file; redacted lines never enter the queue.
- Changes to thresholds are made in the pipeline parameter table and recorded in `Control Runs`; the flow itself holds no thresholds except due-date offsets.
