# governance.md — Governance and access-control design (REQ-V01…V05, DEL-15)

Examiner is **decision support**. Governance makes sure that people and the agent see only what
they need, that every result can be traced to its source, and that nothing the system writes can
close an issue or make a regulatory determination.

Built by `notebooks/08_gold_governance.py` from `notebooks/sql/governance.sql` and
`config/governance.yml` (ADR-029, ADR-030). Labels: **Implemented** = runs in the Free Edition
workspace; **Designed** = documented for production.

## 1. Unity Catalog structure — Implemented

```
examiner_compliance                         (catalog; prod: examiner_compliance_prod)
├── bronze      raw Delta as received (all STRING) + bronze_quarantine          sensitivity=restricted
├── silver      typed, deduplicated, lineage columns; PII masked                 confidential / internal
├── gold        5 data products + v_dash_* widget views                          confidential / internal
├── controls    engine run state (reserved)
├── features    exception_features
├── ml          training set, risk scores, UC model exception_risk_model@champion
├── serving     policy_chunks (+ Vector Search index), v_agent_* views           classification=RESTRICTED
├── monitoring  audit log, eval results, pipeline_runs, notifications, model_metrics, test_runs, v_platform_*
└── reference   lookups, Volume `landing`, mask functions mask_pii_string / mask_pii_date / pii_mask_preview
```
`00_setup_uc` creates the catalog, the 9 schemas (with comments) and the Volume.

## 2. Ownership, comments and tags — Implemented

| Item | What 08 sets |
|---|---|
| Comments | `COMMENT ON TABLE` for the 6 Silver + 5 Gold tables, and a comment on every column of them |
| Owner | `ALTER TABLE … SET OWNER TO <user who runs 08>`. **Production: a group** (`data_engineer`), never one person |
| Table tags | `sensitivity` (internal / confidential / restricted) and `domain` (customer, aml, access, reporting, grc, compliance, policy) on Silver, Gold and the PII Bronze tables; `contains_pii=true` on tables with PII |
| Column tags | `pii=true` + `pii_type` on `customer_name`, `email`, `date_of_birth`, `employee_name` (Silver and Bronze) and `bronze_quarantine.raw_payload` |
| Classification | `serving.policy_chunks`: `classification=RESTRICTED` (the table holds sections of every class; it carries the highest; the retriever filters rows per role, ADR-023) |

Tags make PII searchable (`information_schema.column_tags WHERE tag_name = 'pii'`) and drive
production ABAC policies (Designed: one policy "mask every column tagged pii=true").

## 3. Groups and identities

| Principal | Who | Free Edition |
|---|---|---|
| `compliance_analyst` | Reviews exceptions and evidence | 08 creates it as a workspace-local group; UC cannot grant to it, so GRANTs are Designed |
| `compliance_manager` | Approves / rejects examiner summaries, sees the platform dashboard | same |
| `examiner_agent_sp` | The agent's **service principal** (production) | same; prototype agent runs as the user |
| `data_engineer` | Builds and runs the pipeline; table owner group in production | same |
| `pii_readers` | Needs clear PII (e.g. an investigator, selected managers) | same |
| Pipeline identity | Runs the job (Silver MERGE) — sees clear PII | the user running the job; prod = job service principal (`run_as`) |

Production: groups come from the identity provider through SCIM + SSO; nobody is added by hand. (Designed)

## 4. Least-privilege matrix — GRANTs in `governance.sql` §grants

| Schema / object | data_engineer | compliance_analyst | compliance_manager | examiner_agent_sp |
|---|---|---|---|---|
| bronze | USE, SELECT, MODIFY, CREATE TABLE | — (REVOKE ALL) | — (REVOKE ALL) | — (REVOKE ALL) |
| silver | USE, SELECT, MODIFY, CREATE TABLE | USE, SELECT (PII masked) | USE, SELECT (PII masked) | — (REVOKE ALL) |
| gold | USE, SELECT, MODIFY, CREATE TABLE | USE, SELECT | USE, SELECT + MODIFY on `gold_examiner_summary` (human review) | USE, SELECT |
| ml | + CREATE MODEL | — | USE, SELECT | USE, SELECT |
| serving | USE, SELECT, MODIFY, CREATE TABLE | USE, SELECT | USE, SELECT | USE + SELECT on `v_agent_control_catalogue`, `v_agent_compliance_issues`, `policy_chunks` only |
| monitoring | USE, SELECT, MODIFY, CREATE TABLE | — | USE, SELECT | — |
| features, controls | USE, SELECT, MODIFY, CREATE TABLE | — | — | — |
| reference | + CREATE FUNCTION | — | — | — |
| Volume `reference.landing` | READ, WRITE VOLUME | — | — | — |

Rules a unit test checks (`tests/unit/test_governance.py`): only data_engineer has any Bronze
privilege; the agent has only `USE` / `SELECT`, nothing on Bronze, Silver or monitoring; analysts
have no MODIFY. Column masks run with the table owner's rights, so readers need no EXECUTE on them.

**Free Edition result (workspace run, 2026-11-29):** 08 §4 created the 5 groups with the SDK, but they
are **workspace-local** groups (Free Edition has no account console). Unity Catalog grants only to
account-level principals, so every GRANT failed with `PRINCIPAL_DOES_NOT_EXIST`: `grants OK=0
Designed=33`. 08 prints the 33 statements as "Designed" and continues. All other sections applied
(comments 233, owners 11, tags 24, retention 4, agent views 2, masks 7). Production: account-level
groups synced from the identity provider (SCIM), then the same file applies the GRANTs unchanged.

## 5. Row and column controls

### Column masks — Implemented (ADR-029)
```sql
CREATE OR REPLACE FUNCTION examiner_compliance.reference.mask_pii_string(value STRING) RETURNS STRING
RETURN CASE WHEN is_account_group_member('pii_readers') OR current_user() = '<pipeline identity>'
            THEN value ELSE '***MASKED***' END;
ALTER TABLE examiner_compliance.silver.silver_customer_account ALTER COLUMN customer_name
  SET MASK examiner_compliance.reference.mask_pii_string;           -- also email, employee_name
-- date_of_birth uses mask_pii_date: NULL for non-readers (a DATE cannot hold text)
```
- Why the pipeline identity sees clear values: `merge_latest()` compares target and source values.
  A masked target would look changed and every rerun would update every row. 08 (§5) and 09 rerun
  the MERGE after the masks and assert **0 inserted, 0 updated**.
- Built-ins only in the mask body: MERGE does not support masks with nested functions.
- Demo: one user cannot query as another, so 08 calls `reference.pii_mask_preview(value, reader,
  in_pii_group)` (same rule, reader as a parameter) and shows `DESCRIBE TABLE EXTENDED` +
  `information_schema.column_masks`.
- The agent masks PII again in its tool outputs (`guardrails.mask_pii`): defence in depth.

### Row filter on business unit — Designed
```sql
-- Managers and the pipeline see all rows; others see only the units of their bu_<unit> groups.
CREATE OR REPLACE FUNCTION examiner_compliance.reference.bu_row_filter(business_unit STRING)
RETURNS BOOLEAN
RETURN is_account_group_member('compliance_manager')
    OR current_user() = '<pipeline identity>'
    OR is_account_group_member(concat('bu_', lower(replace(business_unit, ' ', '_'))));

ALTER TABLE examiner_compliance.gold.gold_compliance_exceptions
  SET ROW FILTER examiner_compliance.reference.bu_row_filter ON (business_unit);
ALTER TABLE examiner_compliance.gold.gold_compliance_dashboard
  SET ROW FILTER examiner_compliance.reference.bu_row_filter ON (business_unit);
```
Not built: one Free Edition user cannot show it, and it needs one group per unit
(`bu_treasury_ops`, `bu_retail_banking`, …). The `ALL` rows of the dashboard table would need
`business_unit = 'ALL'` allowed for managers only. Production alternative: an ABAC policy on a
`business_unit` tag.

## 6. Lineage — Implemented

| Level | How |
|---|---|
| Table and column | Unity Catalog lineage (automatic for notebooks, jobs and views; Catalog Explorer → Lineage) |
| Record | Our `lineage_ref` on each evidence row: `silver.silver_employee_access@v<delta version>\|batch=<batch_id>\|hash=<record_hash>` |
| Silver → Bronze | `bronze_record_hash`, `bronze_batch_id`, `source_file` on every Silver row |
| Control logic | `control_logic_applied` (rendered SQL) + `rule_version` on evidence and results |

Bronze is insert-only (MERGE on `record_hash`), so the `hash=` part always resolves to the exact
row the source sent, unchanged. 08 §5 resolves `EVD-10025-01` this way after the masks are set.

## 7. Audit

| What | Where | Label |
|---|---|---|
| Every agent prompt (emails masked), tool call, input, output hash, latency, status | `monitoring.agent_audit_log` (append-only, 7-year retention) | Implemented |
| Human review decision (who, when, why) | `gold.gold_examiner_summary` + a `record_human_review` audit row | Implemented |
| Every pipeline step (rows, status, error) | `monitoring.pipeline_runs` | Implemented |
| Data access (who read / changed which table) | `system.access.audit` (UC audit system table) | Implemented: readable in Free Edition; 08 §6 shows the last 20 events on the catalog (user, service, action, object, status) |
| LLM payloads, token usage | AI Gateway inference tables on the serving endpoint | Designed |

## 8. Retention and evidence versioning — Implemented

- `delta.logRetentionDuration` and `delta.deletedFileRetentionDuration` = **2,555 days (7 years)** on
  `gold_compliance_evidence`, `gold_compliance_exceptions`, `gold_examiner_summary` and
  `monitoring.agent_audit_log`.
- **Time travel** (`SELECT … VERSION AS OF n` / `TIMESTAMP AS OF`) shows exactly what the system had
  on a given day. 08 §5 reads the first version of `gold_compliance_evidence`.
- **No VACUUM below retention:** VACUUM (also the automatic one of predictive optimization) never
  deletes files younger than `deletedFileRetentionDuration`. Never run `VACUUM … RETAIN n HOURS`
  with a shorter value, and never set `spark.databricks.delta.retentionDurationCheck.enabled=false`.
- **Masked tables:** Delta time travel is not supported on tables with a table-level column mask
  (`silver_customer_account`, `silver_employee_access`). Their record lineage goes through Bronze
  (above). If a past Silver version is needed, an owner drops the mask, reads, and sets it again
  (all in the audit log). Production: ABAC policies (time travel with ABAC is in Beta on DBR 19).
- Gold tables are only written with MERGE / `replaceWhere`, never dropped, so the history is continuous.
- Production: evidence exports to WORM storage for the regulatory retention period (Designed).

## 9. Environment separation — Designed (one workspace in Free Edition)

| | dev | test | prod |
|---|---|---|---|
| Workspace | Free Edition (this one) | separate workspace | separate workspace |
| Catalog | `examiner_compliance` | `examiner_compliance_test` | `examiner_compliance_prod` (bundle target `prod`) |
| Data | synthetic | synthetic + masked copies | real (never copied to dev/test) |
| Runs as | the developer | CI service principal | job service principal (`run_as` in `databricks.yml`) |
| Deploy | `databricks bundle deploy -t dev` | CI after merge | CI after a manual approval (GitHub environment) |

Each catalog is bound to its workspace (workspace-catalog binding), so prod data cannot be read from dev.

## 10. Agent access restrictions — Implemented (service principal and AI Gateway: Designed)

| Layer | Restriction |
|---|---|
| Identity | Production: own service principal `examiner_agent_sp` with SELECT only on Gold, ML and the serving views (§4). Prototype: runs as the user |
| Database | `Db.query()` accepts only one `SELECT` (no `;`, no `--`); values are bound as named parameters, never formatted into SQL (ADR-025) |
| Tools | Allowlist of 6 read-only tools; `record_human_review` is not a tool; `run_control_test` reads the stored result, never re-runs the engine (ADR-026) |
| Input | IDs checked by regex (`^EXC-\d{5}$`, …); free-text SQL, action verbs (close, approve, file, …) and determination requests are refused before any tool call |
| Output | Every bullet tagged FACT / MODEL OUTPUT / RECOMMENDATION; forbidden wording check; PII masked; "Human Review Required: YES" set by code |
| Policies | Role → allowed classifications (analyst never gets RESTRICTED) |
| Writes | The agent writes nothing; the notebook writes the audit rows and the summary as `PENDING_REVIEW` (insert-only) |
| Gateway | AI Gateway on the chat endpoint: rate limits, PII / safety guardrails, payload logging (Designed) |

Proof in the workspace: 07 agent eval (7/7) and 09 negative tests (close, SQL injection,
determination, RESTRICTED document).
