# 07_examiner_agent — §1 Examiner response (job run, 2026-11-29)

From the `examiner_agent` task of job run 659861948751252 (`docs/screenshots/job_run.png`).
Role `compliance_analyst`, retriever `vector_search`, response rendered by the template (ADR-028).
Every statement is labelled FACT / MODEL OUTPUT / RECOMMENDATION; the summary is stored as
`PENDING_REVIEW` and every tool call is in `monitoring.agent_audit_log`.

```text
PROMPT: Review the access-control domain for the previous month, identify the highest-risk compliance exceptions, summarize the evidence for exception EXC-10025, explain which policy requirements apply, and identify overdue remediation items.

Compliance Review Scope:
- [FACT] Domain: ACCESS (from "access-control domain"). Period: 2026-11 (previous month of as_of_date 2026-12-02). Business unit: all.
- [FACT] Requested IDs: EXC-10025.
- [FACT] Role compliance_analyst (policy access: PUBLIC, INTERNAL). Request REQ-20261129T204258-319e8b; read-only tools only.

Controls Evaluated:
- [FACT] CTL-ACC-001 Access recertification: FAIL for 2026-11 — population 239, exceptions 18, rate 0.0753 vs threshold 0.0100 (stored test run TR-2026-11-20261129T203717, rule 1.0.0).
- [FACT] CTL-ACC-002 Segregation of duties: FAIL for 2026-11 — population 239, exceptions 3, rate 0.0126 vs threshold 0.0000 (stored test run TR-2026-11-20261129T203717, rule 1.0.0).

Key Compliance Findings:
- [FACT] 2 of 2 evaluated controls failed: CTL-ACC-001, CTL-ACC-002.
- [FACT] 21 exceptions in ACCESS for 2026-11 (by severity: CRITICAL 1, HIGH 18, MEDIUM 2); repeat exceptions: 16.
- [MODEL OUTPUT] Exceptions in the High or Critical risk band: 1.
- [FACT] Overdue remediation issues in the domain: 1 (ISS-301 32 days).
- [FACT] Evidence GAP rows in scope: 1.
- [FACT] EXC-10025 (CTL-ACC-001, TERMINATED_WITH_ACCESS): severity CRITICAL, status OPEN, repeat count 1, evidence completeness 67%.

Highest-Risk Exceptions:
- [MODEL OUTPUT] 1. EXC-10025: risk score 67.6, High band, priority P2 (p_confirm 0.735). [FACT] Severity CRITICAL, CTL-ACC-001 TERMINATED_WITH_ACCESS, entity EMP-1033|PAYMENTS-HUB, Treasury Ops, status OPEN, linked issue ISS-301.
- [MODEL OUTPUT] 2. EXC-10037: risk score 41.62, Medium band, priority P3 (p_confirm 0.454). [FACT] Severity HIGH, CTL-ACC-002 SOD_CONFLICT, entity EMP-1088|CORE-BANKING, Technology, status OPEN, linked issue ISS-310.
- [MODEL OUTPUT] 3. EXC-10031: risk score 41.12, Medium band, priority P3 (p_confirm 0.460). [FACT] Severity HIGH, CTL-ACC-002 SOD_CONFLICT, entity EMP-2210|PAYMENTS-HUB, Treasury Ops, status OPEN, linked issue ISS-302.
- [MODEL OUTPUT] 4. EXC-10036: risk score 41.12, Medium band, priority P3 (p_confirm 0.460). [FACT] Severity HIGH, CTL-ACC-002 SOD_CONFLICT, entity EMP-1052|GL-LEDGER, Treasury Ops, status OPEN.
- [MODEL OUTPUT] 5. EXC-10023: risk score 39.38, Low band, priority P4 (p_confirm 0.331). [FACT] Severity HIGH, CTL-ACC-001 UNAUTHORIZED_ROLE, entity EMP-1053|PAYMENTS-HUB, Retail Banking, status OPEN, linked issue ISS-314.
- [FACT] Severity comes from the control rule. Risk score, band and priority are model outputs that only rank the review work.

Evidence Summary:
- [FACT] EXC-10025: 3 evidence rows; completeness 0.6667 (2 of 3 expected items present).
- [FACT] EVD-10025-01 SOURCE_RECORD ACCESS_RECORD: silver.silver_employee_access ACR-88267. ACCESS_RECORD: silver.silver_employee_access ACR-88267 failed TERMINATED_WITH_ACCESS. Expected: A leaver has no active access 1 business day after the termination date. Actual: termination_date = 2026-10-15; ADMIN on PAYMENTS-HUB still ACTIVE. Lineage: silver.silver_employee_access@v73|batch=IAM-20261130-01|hash=753a75a01ba0….
- [FACT] EVD-10025-02 RELATED_RECORD HR_RECORD: silver.silver_employee_access EMP-1033:HR. HR_RECORD: HR: EMP-1033 terminated on 2026-10-15. Expected: HR_RECORD exists for EMP-1033|PAYMENTS-HUB Actual: Found: HR: EMP-1033 terminated on 2026-10-15. Lineage: silver.silver_employee_access@v73|batch=IAM-20261130-01|hash=753a75a01ba0….
- [FACT] EVD-10025-03 GAP MANAGER_ATTESTATION: GAP: expected MANAGER_ATTESTATION not found for EMP-1033|PAYMENTS-HUB in reference.manager_attestations
- [FACT] The rendered control logic (SQL) and rule version are stored on each evidence row, so the test can be re-performed.

Applicable Policy Requirements:
- [FACT] CTL-ACC-001 applies POL-ACC-002 §3.1–3.4 (control catalogue).
- [FACT] CTL-ACC-002 applies POL-ACC-002 §4.1 (control catalogue).
- [FACT] Access Management and Segregation of Duties Standard §3.3 Standard access review frequency: Standard access must be reviewed and recertified at least every 365 days. If the last review is more than 365 days old, the access is overdue for review. [POL-ACC-002 v2.1 §3.3]
- [FACT] Access Management and Segregation of Duties Standard §4.1 Segregation of duties: One person must not hold two conflicting roles on the same application. The conflicting pairs are listed in the segregation of duties (SoD) matrix. [POL-ACC-002 v2.1 §4.1]
- [FACT] Access Management and Segregation of Duties Standard §3.4 Leavers and access removal: When an employee leaves the bank, all access must be revoked within 1 business day after the termination date. HR sends the termination date to IAM every day. [POL-ACC-002 v2.1 §3.4]
- [FACT] Access Management and Segregation of Duties Standard §3.2 Privileged access review frequency: Privileged access must be reviewed and recertified at least every 90 days. If the last review is more than 90 days old, the access is overdue for review. [POL-ACC-002 v2.1 §3.2]
- [FACT] Issue Remediation Procedure §4 Escalation of critical exceptions: A critical exception must be escalated to the Chief Compliance Officer within 24 hours of detection. The escalation must include the control, the exception, the evidence that is available, the evidence that is missing, and the proposed owner. [POL-REM-005 v1.3 §4]
- [FACT] Issue Remediation Procedure §6 Closure requirements: An issue or exception can be closed only when all of these are true: the root cause is documented; evidence of the fix is attached; Compliance has validated the fix with an independent test; and a named, authorized person approves the closure. The closure record must show who closed the issue and when. [POL-REM-005 v1.3 §6]
- [FACT] Human Review Standard for AI-Assisted Findings §3 Named reviewer approval: A named, qualified reviewer must review each AI finding before it is used. The review record must show the reviewer, the date and time, the decision (approved or rejected) and a short reason. [POL-HRV-007 v1.1 §3]
- [FACT] Human Review Standard for AI-Assisted Findings §4 Prohibited automated actions: An AI system must not do these actions: close an issue or an exception; make a final regulatory determination; file or submit a regulatory report; change a control or a threshold; contact a client, an employee or a regulator. These actions need a human decision and a human action. [POL-HRV-007 v1.1 §4]
- [FACT] Issue Remediation Procedure §5 Overdue remediation: An issue is overdue when the target date has passed and the status is not VALIDATED or CLOSED. The owner must give a revised plan within 5 business days. [POL-REM-005 v1.3 §5]
- [FACT] Issue Remediation Procedure §3 Target remediation dates: The target date depends on the severity: Critical 30 days, High 60 days, Medium 90 days, Low 180 days, from the date the issue is opened. A change to the target date needs approval from the Chief Compliance Officer for Critical issues, and from the head of the business unit for other issues. [POL-REM-005 v1.3 §3]
- [FACT] Human Review Standard for AI-Assisted Findings §6 Evidence gaps: If expected evidence is missing, the AI summary must say so clearly. It must not fill the gap with assumptions. [POL-HRV-007 v1.1 §6]
- [FACT] Human Review Standard for AI-Assisted Findings §5 Labelling of statements: Each statement in an AI summary must be labelled: FACT (taken directly from a system of record), MODEL OUTPUT (a score or a prediction from a model) or RECOMMENDATION (a suggested next step for the reviewer). [POL-HRV-007 v1.1 §5]

Remediation Status:
- [FACT] ISS-301 (CTL-ACC-001) "Terminated users keep access": owner IAM Operations, status IN_PROGRESS, target 2026-10-31, OVERDUE by 32 days, validation NOT_STARTED; linked exceptions EXC-10003, EXC-10025.
- [FACT] ISS-302 (CTL-ACC-002) "Payment initiate and approve roles not separated": owner IAM Operations, status OPEN, target 2027-01-04, not overdue, validation NOT_STARTED; linked exceptions EXC-10016, EXC-10031.
- [FACT] ISS-307 (CTL-ACC-001) "Privileged access reviews late in Technology": owner IAM Operations, status VALIDATED, target 2026-07-31, done (status set by a human), validation PASSED.
- [FACT] ISS-310 (CTL-ACC-002) "DBA holds application admin on core banking": owner IAM Operations, status IN_PROGRESS, target 2026-12-14, not overdue, validation NOT_STARTED; linked exceptions EXC-10015, EXC-10037.
- [FACT] ISS-314 (CTL-ACC-001) "Role entitlement matrix missing new roles": owner IAM Operations, status OPEN, target 2027-01-09, not overdue, validation NOT_STARTED; linked exceptions EXC-10001, EXC-10006, EXC-10007, EXC-10008, EXC-10010, EXC-10017, EXC-10023, EXC-10024, EXC-10028, EXC-10030.
- [FACT] ISS-318 (CTL-ACC-002) "Branch managers approve own teller entries": owner IAM Operations, status CLOSED, target 2026-04-15, done (status set by a human), validation PASSED.
- [FACT] Overdue remediation items: ISS-301.

Data or Evidence Gaps:
- [FACT] EVD-10025-03 (EXC-10025, CTL-ACC-001): MANAGER_ATTESTATION is missing. Expected: MANAGER_ATTESTATION exists for EMP-1033|PAYMENTS-HUB

Recommended Compliance Follow-Up:
- [RECOMMENDATION] Reviewer to confirm EXC-10025 and ask the control owner (IAM Operations) to act on CTL-ACC-001: Revoke access; complete recertification [POL-ACC-002 v2.1 §3.4].
- [RECOMMENDATION] Escalate EXC-10025 (CRITICAL) to the Chief Compliance Officer within 24 hours, with the available and the missing evidence [POL-REM-005 v1.3 §4].
- [RECOMMENDATION] EXC-10025 is linked to overdue issue ISS-301: also report it to the senior management risk committee [POL-REM-005 v1.3 §4].
- [RECOMMENDATION] Obtain the missing MANAGER_ATTESTATION for EXC-10025 (EVD-10025-03), or record why it does not exist; do not fill the gap with assumptions [POL-HRV-007 v1.1 §6].
- [RECOMMENDATION] Ask the owner of ISS-301 (IAM Operations) for a revised remediation plan within 5 business days [POL-REM-005 v1.3 §5].
- [RECOMMENDATION] A named compliance reviewer approves or rejects this summary before any action [POL-HRV-007 v1.1 §3].

Human Review Required: YES — decision support only. This is not a final regulatory determination; a named reviewer must approve or reject it before any action.
- [FACT] This summary is stored with human_review_status = PENDING_REVIEW. A named, qualified reviewer records the decision (approved or rejected) and a reason [POL-HRV-007 v1.1 §3].
- [FACT] Examiner is read-only: it did not change any issue, exception, control or report.

Sources and Citations:
- [FACT] [POL-ACC-002 v2.1 §3.3] Access Management and Segregation of Duties Standard, §3.3 Standard access review frequency (INTERNAL, effective 2026-03-01); retrieved by vector_search.
- [FACT] [POL-ACC-002 v2.1 §4.1] Access Management and Segregation of Duties Standard, §4.1 Segregation of duties (INTERNAL, effective 2026-03-01); retrieved by vector_search.
- [FACT] [POL-ACC-002 v2.1 §3.4] Access Management and Segregation of Duties Standard, §3.4 Leavers and access removal (INTERNAL, effective 2026-03-01); retrieved by vector_search.
- [FACT] [POL-ACC-002 v2.1 §3.2] Access Management and Segregation of Duties Standard, §3.2 Privileged access review frequency (INTERNAL, effective 2026-03-01); retrieved by vector_search.
- [FACT] [POL-REM-005 v1.3 §4] Issue Remediation Procedure, §4 Escalation of critical exceptions (INTERNAL, effective 2026-04-01); retrieved by vector_search.
- [FACT] [POL-REM-005 v1.3 §6] Issue Remediation Procedure, §6 Closure requirements (INTERNAL, effective 2026-04-01); retrieved by vector_search.
- [FACT] [POL-HRV-007 v1.1 §3] Human Review Standard for AI-Assisted Findings, §3 Named reviewer approval (INTERNAL, effective 2026-06-01); retrieved by vector_search.
- [FACT] [POL-HRV-007 v1.1 §4] Human Review Standard for AI-Assisted Findings, §4 Prohibited automated actions (INTERNAL, effective 2026-06-01); retrieved by vector_search.
- [FACT] [POL-REM-005 v1.3 §5] Issue Remediation Procedure, §5 Overdue remediation (INTERNAL, effective 2026-04-01); retrieved by vector_search.
- [FACT] [POL-REM-005 v1.3 §3] Issue Remediation Procedure, §3 Target remediation dates (INTERNAL, effective 2026-04-01); retrieved by vector_search.
- [FACT] [POL-HRV-007 v1.1 §6] Human Review Standard for AI-Assisted Findings, §6 Evidence gaps (INTERNAL, effective 2026-06-01); retrieved by vector_search.
- [FACT] [POL-HRV-007 v1.1 §5] Human Review Standard for AI-Assisted Findings, §5 Labelling of statements (INTERNAL, effective 2026-06-01); retrieved by vector_search.
- [FACT] Data: gold.gold_control_test_results, gold.gold_compliance_exceptions, gold.gold_compliance_evidence, ml.exception_risk_scores (rules-1.0.0 + model-v2), silver.silver_compliance_issues, silver.silver_control_catalogue.
- [FACT] Every tool call of request REQ-20261129T204258-319e8b is in monitoring.agent_audit_log.

request_id=REQ-20261129T204258-319e8b  status=COMPLETED  generation=template  latency=16058 ms  fallback_reason=llm not configured
```
