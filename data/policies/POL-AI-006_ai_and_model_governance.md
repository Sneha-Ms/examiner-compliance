---
doc_id: POL-AI-006
title: AI and Model Governance Policy
version: "1.0"
effective_date: 2026-06-01
owner: Head of Model Risk Management
access_classification: INTERNAL
related_controls: []
---

# POL-AI-006 AI and Model Governance Policy

> Synthetic policy for the Examiner prototype. It is not a real CIBC policy.

## 1 Purpose and scope
This policy sets the rules for the use of models and AI systems at the bank, including machine learning risk scores and generative AI assistants.
It follows the principles of OSFI Guideline E-23 Model Risk Management, which applies to federally regulated financial institutions from 1 May 2027.

## 2 Model inventory
Each model and AI system must be recorded in the model inventory with an owner, a purpose, a risk rating and a version.

## 3 Validation before use
A model must be validated before it is used for business decisions. The validation checks the data, the method, the performance and the limitations.
A material change to a model needs a new validation.

## 4 Monitoring
The model owner must monitor the performance of the model and the drift of its input data.
If the performance drops below the agreed level, the owner must review the model and inform Model Risk Management.

## 5 Documentation
Each model must have a model card. The model card states the purpose, the features, the training data, the evaluation results, the explainability method, the known limitations and the human review process.

## 6 Explainability and human oversight
Model outputs at the bank are advisory. A risk score can rank work for reviewers, but it must not make a final decision.
Each output must be explainable: the main factors behind a score must be visible to the reviewer.
Outputs used in compliance must be reviewed by a human before any action. See POL-HRV-007.

## 7 Generative AI controls
Generative AI answers must be grounded in approved sources and must cite them.
If no approved source supports an answer, the assistant must say that the information was not found.
The assistant must use read-only tools, apply access classification rules, and log each prompt, tool call and response for audit.
