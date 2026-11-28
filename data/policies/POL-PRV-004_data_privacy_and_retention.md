---
doc_id: POL-PRV-004
title: Data Privacy and Retention Policy
version: "2.0"
effective_date: 2025-11-01
owner: Chief Privacy Officer
access_classification: INTERNAL
related_controls: [CTL-PRV-001]
---

# POL-PRV-004 Data Privacy and Retention Policy

> Synthetic policy for the Examiner prototype. It is not a real CIBC policy.

## 1 Purpose and scope
This policy protects personal information of clients and employees and sets how long the bank keeps data.
It supports the obligations of the bank under PIPEDA.

## 2 Access classification scheme
Each document and dataset has one access classification:
PUBLIC (anyone), INTERNAL (all employees), CONFIDENTIAL (named teams and managers) and RESTRICTED (a named group only).
An analyst role can see PUBLIC and INTERNAL content. A manager role can also see CONFIDENTIAL content. RESTRICTED content is visible to the AML investigations role only.
Search and AI tools must apply the same classification rules as the source documents.

## 3 Retention and purge
Transaction records and copies of regulatory reports must be kept for at least 5 years.
When the retention period ends, the records must be purged or anonymized within 90 days.
The Data Privacy Office runs a purge check every quarter and records the result.

## 4 Masking of personal information
Personal information, for example client name, date of birth and email, must be masked for users who do not need it for their job.
Employee IDs in analytics are pseudonymized. Employee names are masked for non-managers.

## 5 Personal information in analytics and AI
Analytics and AI tools must use the minimum personal information that is necessary.
Prompts and outputs of AI tools must not show unmasked personal information to users who are not allowed to see it.
Test and demo environments must use synthetic data only.
