# domain_context.md — Business context (plain language)

Use this file to understand **why** each table and control exists.

## 1. Controls and the three lines of defence
- A **control** is a rule or a check. It stops a risk or finds it quickly. Each control has an owner and a test.
- **Line 1 (business):** does the controls every day (e.g. a supervisor approves a payment).
- **Line 2 (Compliance and Risk):** monitors and tests Line 1. **Examiner is a Line 2 tool.**
- **Line 3 (Internal Audit):** gives independent assurance to the board.

| Domain | Risk | Example control |
|---|---|---|
| AML | Criminal money moves through the bank | Report cash ≥ CAD 10,000 to FINTRAC |
| KYC | Bank does not know its client | Review high-risk clients every year |
| Access | Staff misuse system access | Quarterly access review |
| Segregation of duties | One person does fraud and hides it | Maker cannot approve own payment |
| Regulatory reporting | Wrong or late figures to regulators | Two approvals before submission |
| Privacy and retention | Data leak; data kept for wrong period | Mask PII; delete after retention |
| Model / AI governance | Model gives wrong decisions | Validate, monitor, model card |
| Issue remediation | Known problems stay open | Fix by target date; validate |

## 2. Regulators and reports (Canada)
- **FINTRAC** (AML regulator): Large Cash Transaction Report (LCTR), cash ≥ CAD 10,000, due in 15 calendar days; Electronic Funds Transfer Report (EFTR), international EFT ≥ CAD 10,000, due in 5 business days; Suspicious Transaction Report (STR), as soon as practicable; the **24-hour rule** adds transactions together in a 24-hour window. Report copies are kept for at least 5 years.
- **OSFI** (prudential regulator): regular regulatory returns (capital, liquidity). Guideline **E-23 Model Risk Management** takes effect **1 May 2027** for all federally regulated financial institutions. Also B-13 (technology and cyber risk), B-10 (third-party risk).
- **PIPEDA**: federal privacy law.
- Facts checked on 2026-11-28 (fintrac-canafe.canada.ca, osfi-bsif.gc.ca). Synthetic policies in this project are **not** real CIBC policies.

## 3. Datasets: business meaning and risk
- **Customer and account (KYC master):** risk rating drives monitoring intensity. Dormant accounts (no client activity ≥ 12 months) are targets for takeover fraud. Activity after the close date = data or fraud problem.
- **Transactions:** the main AML population. Risks: laundering, structuring, fraud, sanctions.
- **Employee access (IAM + HR):** who can do what in which application. **Recertification** = a manager confirms at fixed intervals that the person still needs the access. **Privileged access** = admin-level rights, higher risk, reviewed more often. Risk: a terminated employee keeps access.
- **Regulatory reporting:** reports sent to FINTRAC and OSFI. Risks: missing, late, unapproved or wrong figures lead to penalties and regulator findings.
- **Control catalogue:** the register of all controls (in a GRC tool in a real bank). In Examiner it **drives the engine**.
- **Compliance issues / remediation:** a failed control opens an issue. Life cycle: OPEN → IN_PROGRESS → REMEDIATED (owner says fixed) → VALIDATED (Compliance retests) → CLOSED (**human only**). Overdue = past target date and not closed. Regulators react strongly to known issues that stay open.

## 4. The seven synthetic policies
| Doc | Key requirements | Controls | Class |
|---|---|---|---|
| POL-AML-001 AML Transaction Monitoring v3.2 | LCTR in 15 days; 24-hour rule; second approver ≥ 10,000; structuring and high-risk geography monitoring; dormant activity review | TXN-001/002/003 | INTERNAL |
| POL-ACC-002 Access & SoD Standard v2.1 | Privileged review every 90 days; standard 365 days; revoke in 1 business day after termination; maker ≠ checker | ACC-001/002 | INTERNAL |
| POL-REG-003 Regulatory Reporting v1.4 | Two approvals; reconcile within 1%; submit by due date; late-filing escalation | REG-001 | CONFIDENTIAL |
| POL-PRV-004 Data Privacy & Retention v2.0 | Mask PII; retention ≥ 5 years for transaction reports; purge after retention; access classification scheme | PRV-001 | INTERNAL |
| POL-REM-005 Issue Remediation Procedure v1.3 | Targets: Critical 30 / High 60 / Medium 90 days; Critical escalation to CCO in 24 h; closure needs root cause + fix evidence + independent validation | all | INTERNAL |
| POL-AI-006 AI & Model Governance v1.0 | Model inventory, validation, monitoring, model card; aligned with OSFI E-23 | scoring, agent | INTERNAL |
| POL-HRV-007 Human Review Standard v1.1 | AI output is advisory; named reviewer approves; AI never closes an issue or makes a determination | agent | INTERNAL |
| POL-AML-008 AML Investigation Playbook v1.0 | RESTRICTED. Used to prove the access-classification filter | — | RESTRICTED |

The access classifications are PUBLIC, INTERNAL, CONFIDENTIAL and RESTRICTED. An analyst role sees PUBLIC and INTERNAL. A manager role adds CONFIDENTIAL. RESTRICTED is visible to the AML investigations role only.

## 5. The five required RAG questions → expected source
1. Evidence required before an exception can be closed → POL-REM-005 §(closure)
2. Review frequency for privileged access → POL-ACC-002 §3.2 (90 days)
3. Controls for transaction approval and release → POL-AML-001 §4 + POL-ACC-002 §4 (maker-checker)
4. Escalation process for a critical exception → POL-REM-005 §(escalation)
5. Human-review requirements for AI findings → POL-HRV-007 + POL-AI-006
