---
doc_id: POL-AML-001
title: AML Transaction Monitoring Policy
version: "3.2"
effective_date: 2026-01-15
owner: Chief Anti-Money Laundering Officer
access_classification: INTERNAL
related_controls: [CTL-TXN-001, CTL-TXN-002, CTL-TXN-003]
---

# POL-AML-001 AML Transaction Monitoring Policy

> Synthetic policy for the Examiner prototype. It is not a real CIBC policy.

## 1 Purpose and scope
This policy sets the rules to detect, approve and report transactions that can show money laundering or terrorist financing.
It applies to all client transactions in all channels: branch, ATM, online, mobile, card and wire.
It supports the obligations of the bank under the Proceeds of Crime (Money Laundering) and Terrorist Financing Act and the FINTRAC guidance.

## 2 Roles and responsibilities
Line 1 (Payments Operations, Retail Banking Operations) does the daily approvals and the first review of alerts.
Line 2 (AML Monitoring Unit and Compliance) sets the monitoring rules, tests the controls and reviews the alerts that Line 1 escalates.
The Chief Anti-Money Laundering Officer owns this policy and approves all changes to the thresholds.

## 3 Definitions
A large transaction is a transaction of CAD 10,000 or more, or the equivalent in another currency.
A cash transaction is a cash deposit or a cash withdrawal.
An international electronic funds transfer (EFT) is a wire or EFT that goes to, or comes from, a country other than Canada.
A dormant account is an account with no client-initiated activity for 12 months or more.

## 4.1 Transaction release (maker-checker)
The person who initiates a payment (the maker) must not release it alone.
A second person (the checker) must review the payment details before release.
The checker must not be the same person as the maker. The payment system must enforce this rule.
See also POL-ACC-002 §4.1 for the access roles that support maker-checker.

## 4.2 Second approver for large payments
A payment of CAD 10,000 or more must have a second approver before release.
The approver must record an approval ID in the payment system.
The payment must also have supporting evidence, for example a signed client instruction or an invoice. The evidence ID must be stored with the payment.
If a large payment was released without an approval or without evidence, Payments Operations must get a retroactive approval, review the payment and decide with Compliance if a report is necessary.

## 4.3 Large cash transaction reporting (LCTR)
The bank must report each cash transaction of CAD 10,000 or more to FINTRAC in a Large Cash Transaction Report.
The report is due within 15 calendar days after the transaction.
The 24-hour rule applies: two or more cash transactions by or for the same person within 24 consecutive hours that total CAD 10,000 or more must be reported as one large cash transaction.

## 4.4 Electronic funds transfer reporting (EFTR)
The bank must report each international EFT of CAD 10,000 or more to FINTRAC.
The report is due within 5 business days after the transfer.
The 24-hour rule also applies to EFTs.

## 5.1 Structuring monitoring
Structuring means splitting cash into amounts just under the reporting threshold to avoid a report.
The monitoring system must create an alert when a client makes 3 or more cash deposits, each between CAD 9,000 and CAD 9,999.99, within 24 hours, with a total of CAD 10,000 or more.

## 5.2 High-risk geography monitoring
The monitoring system must create an alert when a transaction goes to, or comes from, a country on the bank high-risk country list and the amount is CAD 5,000 or more.
The AML Monitoring Unit updates the high-risk country list at least every quarter.

## 5.3 Alert handling and suspicious transaction reports
An analyst must review each alert and record the result.
If there are reasonable grounds to suspect money laundering, the analyst escalates to the AML Investigations team.
Only a human investigator decides to file a Suspicious Transaction Report (STR). The STR must be filed as soon as practicable.
An automated system can rank alerts but must not decide to file or not to file an STR.

## 6.1 Dormant-account activity
A completed client-initiated transaction of CAD 5,000 or more on a dormant account must be reviewed before more activity is allowed.
Retail Banking Operations must contact the client, verify the identity of the client and, if necessary, put a hold on the account.
Dormant accounts are a known target for account takeover fraud.

## 7 Record keeping
The bank must keep transaction records, alert reviews and report copies for at least 5 years.

## 8 Breaches and exceptions
A failed control test or a breach of this policy must be recorded as a compliance exception.
Remediation follows POL-REM-005 Issue Remediation Procedure.
