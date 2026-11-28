# Examiner — AI-Powered Compliance Monitoring and Regulatory Controls Platform

Prototype on **Databricks Free Edition** for the CIBC Data Analytics Engineer technical assessment.

> Examiner is a compliance **decision-support** platform. It never makes a final regulatory
> determination, never closes a compliance issue and never takes external action without human review.

## What it does
Raw synthetic compliance data → Bronze → Silver → Gold → metadata-driven control tests →
exceptions and risk scores → traceable evidence → policy RAG with citations → Examiner
agent (read-only tools) → dashboards and human review.

## Start here
| If you are… | Read |
|---|---|
| A reviewer | `docs/architecture.md`, `docs/specs.md` |
| Running the build | `docs/plan.md`, `docs/operations.md` (written in Block D) |

## Repository layout
```
src/examiner/     reusable modules (datagen, ingest, controls, evidence, scoring, rag, agent)
notebooks/        thin notebooks in run order (00_setup_uc … 09_tests)
tests/            unit / integration / agent tests
config/           environment, control rules, scoring, RAG settings
resources/        Asset Bundle jobs and dashboards
docs/             specs, plan, architecture, data dictionary, ADRs, model card, governance
data/policies/    synthetic policy documents
```

## Status
See `docs/progress.md`. Feature labels (Implemented / Simulated / Designed) are in `docs/specs.md`.
