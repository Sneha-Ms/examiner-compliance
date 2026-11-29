# architecture.md — Examiner architecture

## 1. End-to-end flow

```
Synthetic sources (CSV / JSON / Markdown) → UC Volume /Volumes/examiner_compliance/reference/landing/
        │
        ▼
BRONZE   Auto Loader (availableNow) + MERGE on record_hash  → bronze_* + bronze_quarantine
        │
        ▼
SILVER   types, CAD conversion, status mapping, dedup (latest wins), joins, business rules,
         late-arrival MERGE, lineage columns                 → silver_*
        │
        ▼
CONTROLS Metadata-driven engine: silver_control_catalogue + config/control_rules.yml
         → gold_control_test_results, gold_compliance_exceptions, monitoring.notifications
        │
        ▼
EVIDENCE Evidence builder: source + related records, expected/actual/variance, GAP rows
         → gold_compliance_evidence
        │
        ▼
SCORING  features.exception_features → rule score + MLflow model (UC alias champion)
         → ml.exception_risk_scores → risk_score written back to exceptions
        │
        ▼
GOLD     gold_compliance_dashboard (aggregates)
        │
        ├──► RAG     policies → section chunks + metadata → serving.policy_chunks
        │            → Vector Search Delta Sync index (or TF-IDF fallback) → grounded answer + citations
        │
        ▼
AGENT    Examiner: deterministic orchestrator + 6 read-only tools + template response (LLM rewrite optional)
         → gold_examiner_summary (PENDING_REVIEW) + monitoring.agent_audit_log
        │
        ▼
CONSUME  AI/BI dashboards (Controls, Platform) · human review queue · (Genie, optional)
        │
        ▼
OPERATE  Workflows job DAG · tests · Asset Bundle · lineage · audit · monitoring tables
```

## 2. Unity Catalog layout

```
examiner_compliance
├── bronze       raw Delta + quarantine
├── silver       standardized, deduplicated
├── gold         5 data products
├── controls     control engine run state, rule snapshots
├── features     exception_features
├── ml           training set, risk scores, registered model
├── serving      policy chunks, vector index, agent views
├── monitoring   audit log, eval results, pipeline runs, notifications
└── reference    lookups, landing Volume, pinned IDs, policy docs Volume
```

## 3. Workflow job DAG (`resources/examiner_job.yml`)

```
02_bronze ─► 03_silver ─► 04_controls_evidence ─► 05_risk_scoring ─► 06_rag
     ─► 07_examiner_agent ─► 08_gold_governance ─► 09_tests
```
00_setup_uc and 01_generate_data run manually (demo reset). Job parameters: `catalog`, `as_of_date`, `period`
(passed to the notebook widgets; every other widget keeps its default, ADR-032).
Free Edition limit: ≤5 concurrent tasks; the DAG is linear (one task at a time), serverless,
`max_concurrent_runs: 1`, 2-hour timeout. Deployed with the Asset Bundle (`databricks.yml`, target `dev`).

Model training runs inside 05_risk_scoring in the prototype; production = separate training job.

## 4. Evidence and lineage design

- Each exception has ≥1 evidence row: the failing **source record**, any **related
  records** (e.g. the HR termination row) and **GAP** rows for expected evidence that does not exist.
- `lineage_ref` = `silver.silver_employee_access@v<delta_version>|batch=<batch_id>|hash=<record_hash>`.
  With Delta time travel (`VERSION AS OF`), a reviewer can see the exact row the control saw.
- The engine stores `control_logic_applied` (rendered SQL predicate) and `rule_version`. The test is reproducible.
- `evidence_completeness = present_items / expected_items` (expected items are defined per control in `control_rules.yml`).
- Unity Catalog lineage gives table- and column-level lineage automatically. The record-level
  lineage is our own `lineage_ref`.

## 5. Agent design (Examiner)

- **Orchestrator:** deterministic Python planner (ADR-008). It parses the scope (domain, period,
  exception IDs) with validation, calls tools in a fixed order, then renders the 11-section
  response **only from tool outputs** with a template (ADR-027, ADR-028).
- **Tools:** six Python functions in `src/examiner/agent/tools.py`. Each one runs a
  **parameterized, pre-written** SELECT on gold / ml / silver issue tables (or the policy retriever),
  through `Db.query(sql, params)` with named markers (ADR-025). Inputs are validated with regex
  (`^EXC-\d{5}$`, `^CTL-[A-Z]{3}-\d{3}$`, `^ISS-\d{3}$`, `^\d{4}-\d{2}$`). `run_control_test` returns
  the stored latest result; it never re-runs the engine (ADR-026).
- **Guardrails:** tool allowlist; reject inputs that contain SQL keywords or `;`; refuse
  action verbs (close, approve, delete, file, submit); PII masked in tool outputs; every
  statement tagged FACT / MODEL OUTPUT / RECOMMENDATION; "Human Review Required: YES" always.
- **Audit:** every prompt, tool call, input, output hash, latency and timestamp → `monitoring.agent_audit_log`.
- **LLM:** Databricks Foundation Model API, pay-per-token `databricks-meta-llama-3-3-70b-instruct`
  (available in Free Edition), temperature 0. It writes the grounded RAG answers (06, ADR-024). For
  the agent it is off by default (ADR-028): it can only reword the template, the rewrite must pass the
  same validator, and it cost ~78 s per scenario. See ADR-009.
- **RAG (06):** policy sections → `serving.policy_chunks` (CDF) → Vector Search Delta Sync index
  (endpoint `examiner-vs`, managed embeddings) or the TF-IDF fallback (ADR-021) → role filter
  (ADR-023) → `min_score` (ADR-022) → cited answer or "Not found in approved documents."
- **RAG production design (REQ-A08, Designed):** the same index on a Standard endpoint per
  environment; the RAG chain and the agent packaged as one MLflow ResponsesAgent and served on
  Model Serving; AI Gateway on the chat endpoint (rate limits, PII and safety guardrails, inference
  tables for payload logging, usage tracking); Mosaic AI Agent Evaluation with the eval sets of
  `docs/evaluation.md` as the regression gate in CI; the role filter mapped from UC groups.
- **Production design:** package as an MLflow ChatAgent / ResponsesAgent, deploy on
  Model Serving, put AI Gateway in front (rate limits, guardrails, payload logging,
  usage tracking), evaluate with Mosaic AI Agent Evaluation, run as a service principal with read-only grants.

## 6. Free Edition mapping

Free Edition facts (checked 2026-11-28, https://docs.databricks.com/aws/en/getting-started/free-edition-limitations):
serverless compute only; one SQL warehouse (2X-Small); max 5 concurrent job tasks;
one active pipeline per type; one Vector Search (AI Search) endpoint with one unit
(no Direct Vector Access, so Delta Sync index only); limited model serving (no GPU,
no provisioned throughput, some models unavailable); up to 3 Apps; no Agent Bricks,
no Scala/R; no SSO/SCIM, no account console; a daily quota stops compute until reset.

| Capability | Free Edition approach | Label |
|---|---|---|
| Delta Lake, Bronze/Silver/Gold | Serverless notebooks + Delta | Implemented |
| Incremental ingestion | Auto Loader, `availableNow` trigger | Implemented |
| Lakeflow Declarative Pipelines (DLT) | Notebook MERGE pipeline instead; DLT version documented | Designed |
| Workflows | One job with task DAG | Implemented |
| Unity Catalog structure, tags, comments, owners | SQL scripts | Implemented |
| Groups / RBAC | GRANT scripts; groups may be limited (no account console) | Implemented where allowed, else Designed |
| Column masks / row filters | Column mask on PII built; row filter documented | Implemented / Designed |
| Lineage | UC lineage UI | Implemented (built in) |
| Audit logs | Own `agent_audit_log` + `pipeline_runs`; `system.access.audit` shown by 08 if readable | Implemented (own logs); system audit Implemented if readable, else Designed |
| MLflow tracking + UC model registry | Yes | Implemented |
| Model Serving for risk model | Batch scoring in job instead | Simulated; serving = Designed |
| Vector Search | 1 endpoint, Delta Sync index, managed embeddings (30-min timebox) | Implemented, else TF-IDF fallback = Simulated |
| LLM (Foundation Model API) | Pay-per-token endpoint if listed | Implemented if available, else template fallback |
| AI Gateway | Configure on the endpoint if available | Designed |
| Agent Evaluation | Own eval tables + MLflow evaluate | Simulated; Mosaic AI Agent Eval = Designed |
| AI/BI Dashboards | Two dashboards on SQL warehouse | Implemented |
| Genie | Space on gold tables | Designed |
| Notifications | `monitoring.notifications` table | Simulated |
| Asset Bundles + CI/CD | `databricks.yml` + GitHub Actions file; deploy from CLI if PAT works | Implemented / Designed |
| Environment separation (dev/test/prod) | Bundle targets; one workspace in Free Edition | Designed |
| Photon, SQL Warehouses, Lakehouse Federation | Documented | Designed |
