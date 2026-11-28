---
doc_id: POL-ACC-002
title: Access Management and Segregation of Duties Standard
version: "2.1"
effective_date: 2026-03-01
owner: Head of Identity and Access Management
access_classification: INTERNAL
related_controls: [CTL-ACC-001, CTL-ACC-002]
---

# POL-ACC-002 Access Management and Segregation of Duties Standard

> Synthetic policy for the Examiner prototype. It is not a real CIBC policy.

## 1 Purpose and scope
This standard sets the rules to grant, review and remove access to bank applications.
It applies to all employees and contractors, and to all applications that hold client, payment or financial data, for example PAYMENTS-HUB, CORE-BANKING, CRM, GL-LEDGER and REG-PORTAL.
The goal is to stop the misuse of access and to make sure that one person cannot do a fraud and hide it.

## 2 Definitions
Privileged access is access that can change the configuration, the data or the security of an application. The ADMIN and DBA roles are privileged.
Standard access is all other access, for example VIEWER, PAYMENT_INITIATE and PAYMENT_APPROVE.
Recertification is the periodic confirmation by a manager that a person still needs an access.
An attestation is the record of that confirmation: who attested, for which access, and when.

## 3.1 Access recertification and role entitlement
Each access must match the role entitlement matrix: the job role of the person must allow that access role on that application.
An access that is not in the matrix is unauthorized and must be removed or formally approved as an exception.
The manager of the person must recertify each access and record an attestation. The attestation is the evidence of the review.

## 3.2 Privileged access review frequency
Privileged access must be reviewed and recertified at least every 90 days.
If the last review is more than 90 days old, the access is overdue for review. IAM Operations must escalate to the manager and, if there is no response in 5 business days, suspend the access.

## 3.3 Standard access review frequency
Standard access must be reviewed and recertified at least every 365 days.
If the last review is more than 365 days old, the access is overdue for review.

## 3.4 Leavers and access removal
When an employee leaves the bank, all access must be revoked within 1 business day after the termination date.
HR sends the termination date to IAM every day. IAM Operations must confirm that each leaver has no active access.
A terminated employee with active privileged access is a critical exception. It must be escalated under POL-REM-005 §4.

## 4.1 Segregation of duties
One person must not hold two conflicting roles on the same application.
The conflicting pairs are listed in the segregation of duties (SoD) matrix. Examples: PAYMENT_INITIATE with PAYMENT_APPROVE on PAYMENTS-HUB (the maker can approve the own payment), and ADMIN with DBA on CORE-BANKING (the person can change data and the audit settings that record the change).
If a conflict is found, IAM Operations must remove one of the roles and Compliance must review the past approvals made by that person.

## 4.2 Dual control in payment applications
Payment applications must enforce dual control: the initiator of a payment cannot approve the same payment.
This system rule supports, but does not replace, the SoD rule in §4.1. See also POL-AML-001 §4.1 and §4.2.

## 5 Exceptions and remediation
Each breach of this standard is recorded as a compliance exception and follows POL-REM-005.
A temporary exception to this standard needs written approval from the Head of IAM and an expiry date.
