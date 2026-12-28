# BRD: P2P Spend Analytics and Invoice-Control Monitoring

| Item | Detail |
|---|---|
| Document | Business Requirements Document (BRD) with functional requirements, user stories, acceptance criteria, UAT and RACI |
| Sponsor | Director of Finance (illustrative role) |
| Author | Himanshu Raghav, Business Analyst |
| Status | Draft for portfolio. Roles and SLAs are illustrative; figures come from the Camden open-data extract |

## 1. Background and problem

The council publishes every payment over £500. In FY2025/26 that was 65,631 lines and £868.71m. Finance has no routine view of supplier concentration, and AP checks for duplicate or split payments by sampling. The extract analysed here shows 776 non-recurring exact-duplicate groups (≥ £1,000) and 15.65% of lines with a redacted or blank supplier name, so both visibility and control need work.

## 2. Objectives

| ID | Objective | Measure |
|---|---|---|
| O1 | Give category managers a monthly spend cube and supplier Pareto | Dashboard live, refreshed by working day 3 |
| O2 | Replace random AP sampling with a risk-based review queue | 100% of High items reviewed within 10 working days |
| O3 | Measure and improve control precision | False-positive rate per test reported monthly; parameters reviewed after 3 cycles |
| O4 | Improve data quality of published spend | One redaction token, no blank supplier names, invoice reference available internally |

## 3. Scope

**In scope:** payments over £500; spend cube; supplier KPIs; control tests T01-T06; review queue and outcome tracking; Power BI report; Power Automate routing.
**Out of scope:** changing the ERP; payroll controls; legal recovery process; publishing personal data.

## 4. Stakeholders

| Stakeholder | Interest |
|---|---|
| Director of Finance (sponsor) | Assurance that payments are controlled; savings |
| AP team lead and AP officers | A workable queue with few false positives |
| Head of Procurement and category managers | Concentration, tail spend, contract consolidation |
| Internal audit | Evidence that controls operate; Benford and threshold indicators |
| Transparency / open data officer | Quality and consistency of the published file |
| Information governance | Redaction rules and personal data |

## 5. Business requirements

| ID | Requirement | Priority (MoSCoW) |
|---|---|---|
| R-01 | Invoice number, PO number and invoice date must be available to the control process (internally if not published) | Must |
| R-02 | Redacted supplier names must use one standard token | Must |
| R-03 | Every payment line must carry a supplier name or the standard redaction token | Must |
| R-04 | The irrecoverable VAT field must be populated or removed from the publication | Should |
| R-05 | Every purpose code must map to exactly one spend category, with addressable and recurring-schedule flags | Must |
| R-06 | Control thresholds must be configurable without code changes and versioned | Must |
| R-07 | Each queue item must record an outcome and a reviewer | Must |
| R-08 | The report must show spend, supplier KPIs and exceptions by month, unit and category | Must |
| R-09 | Redacted lines must never be exposed below the published level of detail | Must |
| R-10 | Monthly run must complete by working day 3 | Should |

## 6. Functional requirements

| ID | Function | Traces to |
|---|---|---|
| FR-01 | Load the monthly spend file and reject it if row count, date range or unique-identifier checks fail | R-08, R-10 |
| FR-02 | Build the supplier key and list supplier keys with 2+ spellings for master-data clean-up | R-08 |
| FR-03 | Apply the purpose map; list unmapped purposes as a DQ failure | R-05 |
| FR-04 | Run T01-T06 using parameters from the parameter table | R-06 |
| FR-05 | Create the review queue with priority and push High items to AP owners | R-07 |
| FR-06 | Capture the outcome, reviewer and date for each item; calculate the false-positive rate per test | R-07 |
| FR-07 | Publish the Power BI dataset with row-level security by directorate for unit managers | R-08, R-09 |

## 7. Non-functional requirements

- **Auditability:** every run stores the input file hash, parameter version and output counts.
- **Reproducibility:** pipeline re-runnable from source data; tests verify headline figures.
- **Security:** queue and outcome data held in the finance SharePoint site; access limited to AP, procurement and audit.
- **Performance:** a full-year run (about 66,000 lines) in under 1 minute on a standard laptop.

## 8. User stories and acceptance criteria

**US-01 Spend cube.** As a category manager, I want spend by category, unit and supplier each month so that I can find consolidation opportunities.

```gherkin
Given the FY2025/26 extract has been loaded
When I open the Spend Overview page
Then total spend equals £868.71m and lines equal 65,631
And the category table totals reconcile to total spend to the penny
```

**US-02 Supplier Pareto.** As the Head of Procurement, I want to see how many suppliers make up 80% of addressable spend so that I can focus sourcing effort.

```gherkin
Given addressable spend excludes payroll, transfers, grants and unidentified suppliers
When I view the Pareto visual
Then it shows 211 suppliers reaching 80% of £538.42m
```

**US-03 Duplicate review queue.** As an AP team lead, I want exact and near-duplicate payments in a prioritised queue so that my team reviews the riskiest items first.

```gherkin
Given a payment run has been loaded
When the control tests complete
Then lines in recurring-schedule categories are not queued by T01
And every queued line shows the tests that flagged it and a High or Medium priority
And a line flagged by 2 or more tests is High priority
```

**US-04 Outcome capture.** As an AP officer, I want to record the outcome of each queue item so that recoveries and false positives are measured.

```gherkin
Given I open a queue item
When I select an outcome and save
Then the item records my name, the date and the outcome
And the item leaves my open list
And the false-positive rate for its test is recalculated in the next refresh
```

**US-05 Threshold configuration.** As the procurement compliance lead, I want to change control thresholds without a code release so that tests follow policy changes.

```gherkin
Given I change split_threshold_gbp from 30000 to 25000 in the parameter table
When the next run completes
Then T03 and T05 use 25000
And the run log records the new parameter version
```

**US-06 Data-quality gate.** As the open data officer, I want the run to report redaction and blank-name issues so that the published file is consistent.

```gherkin
Given the file contains more than one redaction spelling or a blank supplier name
When the DQ checks run
Then the DQ table shows the count for each check
And the run is marked "Passed with warnings"
```

## 9. UAT test cases

| ID | Story | Test | Expected result (FY2025/26 extract) |
|---|---|---|---|
| UAT-01 | US-01 | Total spend and line count | £868.71m; 65,631 lines |
| UAT-02 | US-01 | Sum of category spend equals total | Difference £0.00 |
| UAT-03 | US-02 | Suppliers for 80% of addressable spend | 211 |
| UAT-04 | US-03 | No T01 flags in recurring categories in the queue | 0 rows |
| UAT-05 | US-03 | Queue size and priority split | 3,712 lines; 1,610 High / 2,102 Medium |
| UAT-06 | US-05 | Change T03 threshold and rerun | T03 counts change; run log shows new version |
| UAT-07 | US-06 | Redaction spellings and blank names reported | 3 spellings; 1 blank line |

UAT-01 to UAT-05 and UAT-07 are automated in `tests/test_verification.py`. UAT-06 is run manually by editing `PARAMS`.

## 10. RACI

| Activity | Finance Director | AP lead | AP officers | Procurement | Internal audit | BA / BI |
|---|---|---|---|---|---|---|
| Approve thresholds | A | C | I | R | C | I |
| Monthly run and DQ gate | I | A | I | I | I | R |
| Review queue items | I | A | R | C | I | I |
| Recover duplicates | I | A | R | I | I | I |
| Tune tests after 3 cycles | A | R | C | R | C | R |
| Annual control assurance | I | C | I | C | A/R | C |

## 11. Risks and assumptions

- The open extract is line-level with no invoice reference, so control precision is limited until R-01 is delivered.
- Category mapping is rule-based and needs sign-off by procurement (166 lines are "Other / unclassified").
- Thresholds are illustrative until confirmed against Contract Standing Orders.
- Queue volumes (5.66% of lines) may exceed AP capacity; the priority rule and post-cycle tuning are the mitigation.
