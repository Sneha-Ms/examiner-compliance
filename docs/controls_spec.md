# controls_spec.md — Control catalogue, test logic and planted exceptions

These IDs are **stable**. The demo and the tests depend on them. Do not rename.

Global parameters (from `config/environment.yml`):
- `as_of_date = 2026-12-02`
- `period = 2026-11` → `period_start = 2026-11-01`, `period_end = 2026-11-30`
- Base currency: CAD

---

## 1. Control catalogue (business metadata → `bronze_control_catalogue` CSV)

| control_id | control_name | control_domain | severity | test_type | threshold (max exception rate) | frequency | control_owner | policy_reference | remediation_action | active_flag |
|---|---|---|---|---|---|---|---|---|---|---|
| CTL-TXN-001 | Large transaction approval | AML | HIGH | SQL_RULE | 0.0010 | DAILY | Payments Operations | POL-AML-001 §4.2 | Obtain retroactive approval; review payment; file report if required | Y |
| CTL-TXN-002 | Unusual transaction pattern | AML | HIGH | PATTERN_RULE | 0.0020 | DAILY | AML Monitoring Unit | POL-AML-001 §5.1–5.3 | Investigate; decide on STR (human) | Y |
| CTL-TXN-003 | Dormant-account activity | AML | MEDIUM | SQL_RULE | 0.0050 | DAILY | Retail Banking Ops | POL-AML-001 §6.1 | Contact client; verify identity; hold if needed | Y |
| CTL-ACC-001 | Access recertification | ACCESS | CRITICAL | SQL_RULE | 0.0100 | MONTHLY | IAM Operations | POL-ACC-002 §3.1–3.4 | Revoke access; complete recertification | Y |
| CTL-ACC-002 | Segregation of duties | ACCESS | HIGH | SQL_RULE | 0.0000 | MONTHLY | IAM Operations | POL-ACC-002 §4.1 | Remove conflicting role; review past approvals | Y |
| CTL-REG-001 | Regulatory reporting completeness | REPORTING | CRITICAL | RECON_RULE | 0.0000 | MONTHLY | Regulatory Reporting | POL-REG-003 §2–5 | Submit / approve / correct report; notify regulator if needed (human) | Y |
| CTL-PRV-001 | Data retention purge check | PRIVACY | MEDIUM | SQL_RULE | 0.0000 | QUARTERLY | Data Privacy Office | POL-PRV-004 §3 | Purge expired records | **N** (inactive, proves filter) |

**Test status rule:** `FAIL` if `exception_rate > threshold`, else `PASS`.
If `population_count = 0` → `NO_POPULATION` (also flagged as an evidence gap).

Technical logic (population SQL, exception SQL, entity key, evidence columns) lives in
`config/control_rules.yml`, keyed by `control_id` (see ADR-004).

---

## 2. Control logic

### CTL-TXN-001 — Large transaction approval
- **Population:** `silver_transaction` where `status = 'COMPLETED'` and `transaction_date` in period.
- **Exception:** `amount_cad >= 10000` AND (`approval_id IS NULL` OR `evidence_id IS NULL`).
  Two sub-rules (the OR): `MISSING_APPROVAL` (priority 1, HIGH) and `MISSING_EVIDENCE` (priority 2, MEDIUM).
- **Entity ID:** `transaction_id`.
- **Expected:** "Payments ≥ CAD 10,000 have a second approver and supporting evidence."
- **Actual:** "approval_id = NULL" (or evidence_id = NULL).

### CTL-TXN-002 — Unusual transaction pattern (two sub-rules, one control)
- **Population:** customers with ≥1 completed transaction in period.
- **Sub-rule A, Structuring (`STRUCTURING`):** ≥3 CASH_DEPOSIT transactions, each 9,000–9,999.99 CAD, within 24 hours, total ≥ 10,000.
- **Sub-rule B, High-risk geography (`HIGH_RISK_GEOGRAPHY`):** transaction `country_code` in `reference.high_risk_countries` and `amount_cad >= 5000`.
- **Entity ID:** `customer_id` (sub-rule recorded in `exception_subtype`).
- **Detection confidence:** A = 0.8, B = 0.9.
- Rapid movement is **Designed** (documented as the next sub-rule; the assessment says "or").

### CTL-TXN-003 — Dormant-account activity
- **Population:** accounts with `account_status = 'DORMANT'` at `period_start`.
- **Exception:** a completed customer-initiated transaction (not `WIRE_IN` / `EFT_IN`) with `amount_cad >= 5000` in period (`DORMANT_ACCOUNT_ACTIVITY`).
- **Entity ID:** `account_id`.

### CTL-ACC-001 — Access recertification (four sub-rules)
- **Population:** active access rows in `silver_employee_access` at `period_end`.
- **Sub-rule A, Terminated with access (`TERMINATED_WITH_ACCESS`, CRITICAL):** `termination_date IS NOT NULL` AND `termination_date < period_end - 1 day` AND access still ACTIVE.
- **Sub-rule B, Privileged review overdue (`PRIVILEGED_REVIEW_OVERDUE`, HIGH):** `privileged_access_flag = 'Y'` AND `access_review_date < period_end - 90 days`.
- **Sub-rule C, Standard review overdue (`STANDARD_REVIEW_OVERDUE`, MEDIUM):** `privileged_access_flag = 'N'` AND `access_review_date < period_end - 365 days`.
- **Sub-rule D, Unauthorized role (`UNAUTHORIZED_ROLE`, HIGH):** (`employee_role`, `access_role`, `application_name`) not in `reference.role_entitlement_matrix`.
- **Entity ID:** `employee_id` + `application_name`.

### CTL-ACC-002 — Segregation of duties
- **Population:** distinct employee + application pairs with active access in period (same grain as the entity, ADR-017).
- **Exception:** the same `employee_id` holds a pair of conflicting roles on the same application, from `reference.sod_conflict_matrix` (e.g. `PAYMENT_INITIATE` + `PAYMENT_APPROVE`) (`SOD_CONFLICT`).
- **Entity ID:** `employee_id` + `application_name`.

### CTL-REG-001 — Regulatory reporting completeness (four sub-rules)
- **Population:** expected reports for the period = rows in `reference.report_calendar`. The generator writes one row for each OSFI monthly return and one for each reportable transaction (cash ≥ 10,000 → LCTR; international EFT ≥ 10,000 → EFTR), with `due_date` and `source_amount`.
- **Sub-rule A, Missing (`MISSING_REPORT`):** expected report has no matching row (anti-join).
- **Sub-rule B, Late (`LATE_SUBMISSION`):** `submission_timestamp > due_date` (the generator sets `due_date`: LCTR +15 calendar days, EFTR +5 business days, OSFI monthly +30 days).
- **Sub-rule C, Unapproved (`UNAPPROVED_SUBMISSION`):** `submission_status = 'SUBMITTED'` AND `approval_status <> 'APPROVED'`.
- **Sub-rule D, Unreconciled (`UNRECONCILED_AMOUNT`):** `abs(reported_amount - source_amount) / source_amount > 0.01`; `source_amount` from the calendar (for LCTR/EFTR it equals the transaction amount in `silver_transaction`).
- **Entity ID:** `report_id` (or the expected-report key for missing reports).

### Rules for all controls (ADR-017, ADR-018, ADR-019)
- Sub-rule severity defaults to the catalogue severity; the YAML may set a lower one.
- An entity that fails several sub-rules is **one** exception: `exception_subtype` lists the
  sub-rules by priority (first = primary); severity and detection confidence = the highest.
- `population_count` and `exception_count` count distinct entities.
- Issue links (YAML `issue_links`): CTL-ACC-001 TERMINATED_WITH_ACCESS → ISS-301, UNAUTHORIZED_ROLE → ISS-314;
  CTL-ACC-002 PAYMENTS-HUB → ISS-302, CORE-BANKING → ISS-310; CTL-TXN-001 MISSING_APPROVAL → ISS-320,
  MISSING_EVIDENCE → ISS-309; CTL-TXN-002 STRUCTURING → ISS-303; CTL-TXN-003 → ISS-306;
  CTL-REG-001 LATE_SUBMISSION → ISS-304, UNAPPROVED_SUBMISSION → ISS-308. Otherwise NULL.
- Expected evidence items: TXN-001 transaction + account; TXN-002 transactions + customer profile;
  TXN-003 transaction + account; ACC-001 access record + HR record + manager attestation;
  ACC-002 access records + manager attestation; REG-001 reporting record + source data
  (transaction, or the ledger figure for OSFI returns).

---

## 3. Planted scenarios (the synthetic data generator MUST create these)

| Scenario | Control | Key records | Expected result |
|---|---|---|---|
| PS-01 | CTL-TXN-001 | `TXN-50012`: 25,000 CAD WIRE_OUT, 2026-11-03, approval_id NULL; plus ~14 more | Control FAILS for 2026-11 |
| PS-02a | CTL-TXN-002 | `CUST-0042`: cash deposits 9,500 / 9,800 / 9,700 on 2026-11-12 within 6 hours | Structuring exception |
| PS-02b | CTL-TXN-002 | `CUST-0077` / `ACC-7702`: WIRE_OUT 47,500 CAD to country `IR` on 2026-11-21 | High-risk geography |
| PS-03 | CTL-TXN-003 | `ACC-7781` (CUST-0042) DORMANT since 2024-06; 40,000 ONLINE withdrawal 2026-11-18 | Dormant exception |
| PS-04 | CTL-ACC-001 | `EMP-1033`, Payments Analyst, Treasury Ops; terminated **2026-10-15**; `ADMIN` on `PAYMENTS-HUB`, privileged = Y, still ACTIVE | **`EXC-10025`**, CRITICAL, highest risk score in the ACCESS domain |
| PS-04b | CTL-ACC-001 | ~10 privileged rows with review date > 90 days old; ~5 unauthorized roles | Control FAILS (rate > 1%) |
| PS-04c | CTL-ACC-001 | EMP-1033 also flagged in the **2026-10** run | Repeat exception (raises risk) |
| PS-05 | CTL-ACC-002 | `EMP-2210` holds PAYMENT_INITIATE + PAYMENT_APPROVE on PAYMENTS-HUB; 2 more conflicts | `EXC-10031` HIGH |
| PS-06a | CTL-REG-001 | `TXN-50077`: 12,000 CASH_DEPOSIT 2026-11-03; no LCTR exists | Missing report |
| PS-06b | CTL-REG-001 | `REP-LCTR-0051`: due 2026-11-16, submitted 2026-11-20 | Late report (4 days) |
| PS-06c | CTL-REG-001 | `REP-EFTR-0033`: SUBMITTED, approval_status PENDING | Unapproved report |
| PS-06d | CTL-REG-001 | `REP-OSFI-LIQ-2026-11`: reported 1,200,000; source 1,250,000 (4%) | Unreconciled report |
| PS-07 | Remediation | `ISS-301` "Terminated users keep access", CTL-ACC-001, owner IAM Operations, target **2026-10-31**, IN_PROGRESS, validation NOT_STARTED | Overdue 32 days at as_of_date |
| PS-08 | Remediation | `ISS-305` CTL-TXN-001, VALIDATED + CLOSED (closed by a human, `closed_by = 'mgr_compliance_01'`) | Shows a correct closure path |
| PS-09 | Evidence gap | No manager attestation record for EMP-1033 | EVD-10025-03 = GAP; completeness 67% |
| PS-10 | Data quality | ~2% exact duplicate transactions; ~1% malformed (amount `"12,00x"`, date `"2026-13-45"`); `TXN-50090` is PENDING in drop 1 and COMPLETED in drop 2; ~25 transactions dated 2026-11-29/30 arrive only in drop 2 (late arrivals) | Quarantine, dedup and late-arrival handling are visible |

### Exception ID rule (ADR-005)
- `exception_key = sha2(control_id || entity_id || period)` with `||` as the separator
  (`concat_ws('||', ...)`): stable on reruns.
- `exception_id` is assigned one time on first insert and kept (MERGE on `exception_key`).
- `reference.pinned_exception_ids` reserves `EXC-10025` for PS-04 (`CTL-ACC-001`, `EMP-1033|PAYMENTS-HUB`, `2026-11`) and `EXC-10031` for PS-05.
- Other IDs: max existing ID + 1 (first one `EXC-10001`), in the order (period, control_id, entity_id),
  skipping pinned values. 04 runs 2026-10 first, so October gets EXC-10001…10016 and November
  EXC-10017…10059 (with EXC-10025 and EXC-10031 pinned).

---

## 4. Risk scoring parameters (`config/scoring.yml`)

| Factor | Feature | Normalization | Weight |
|---|---|---|---|
| Severity | `severity_num` (LOW 1 … CRITICAL 4) | /4 | 0.20 |
| Financial / regulatory impact | `log10(impact_amount_cad + 1)` | /6, cap 1 | 0.15 |
| Control criticality | catalogue severity of control | /4 | 0.10 |
| Repeat occurrence | `repeat_count_12m` | /3, cap 1 | 0.10 |
| Exception age | `age_days` | /60, cap 1 | 0.05 |
| Business-unit exposure | open exceptions in BU | /20, cap 1 | 0.05 |
| Evidence completeness | `1 - evidence_completeness` | — | 0.10 |
| Overdue remediation | `days_overdue` on linked issue | /30, cap 1 | 0.15 |
| Detection confidence | rule = 1.0, pattern 0.7–0.9 | — | 0.10 |

- `rule_score = 100 × Σ(weight × normalized_factor)`
- `final_score = 0.6 × rule_score + 0.4 × 100 × p_confirm` (`p_confirm` from the ML model)
- CRITICAL severity → minimum band High.
- Bands: ≥80 Critical (P1) · 60–79 High (P2) · 40–59 Medium (P3) · <40 Low (P4).
- `human_review_required = TRUE` always.
- `top_risk_factors` = the 3 largest weighted contributions.
