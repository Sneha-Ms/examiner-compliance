# 08_gold_governance — workspace run output (2026-11-29)

Databricks Free Edition, catalog `examiner_compliance`, periods 2026-10 and 2026-11.
Copied from the notebook output of the third run (after commit `da3912d`). The workspace user's
e-mail is replaced by `<workspace user>`.

## §4 Governance (`notebooks/sql/governance.sql`)

```
group compliance_analyst   EXISTS
group compliance_manager   EXISTS
group examiner_agent_sp    EXISTS
group data_engineer        EXISTS
group pii_readers          EXISTS
comments     OK=233  Designed=  0
owners       OK= 11  Designed=  0
tags         OK= 24  Designed=  0
retention    OK=  4  Designed=  0
agent_views  OK=  2  Designed=  0
masks        OK=  7  Designed=  0
grants       OK=  0  Designed= 33

Designed (not applied in this workspace): AnalysisException: [RequestId=24a4db94-33b8-46c8-819e-c272e60a0be4 ErrorClass=PRINCIPAL_DOES_NOT_EXIST.PRINCIPAL_DOES_NOT_EXIST] Could not find principal with name data_engineer.
Why: the groups above are workspace-local; Unity Catalog grants need account-level groups (account console / SCIM, not in Free Edition). Production: groups from the identity provider.
  GRANT USE CATALOG ON CATALOG examiner_compliance TO `data_engineer`;
  GRANT USE SCHEMA, SELECT, MODIFY, CREATE TABLE ON SCHEMA examiner_compliance.bronze TO `data_engineer`;
  GRANT USE SCHEMA, SELECT, MODIFY, CREATE TABLE ON SCHEMA examiner_compliance.silver TO `data_engineer`;
  GRANT USE SCHEMA, SELECT, MODIFY, CREATE TABLE ON SCHEMA examiner_compliance.gold TO `data_engineer`;
  GRANT USE SCHEMA, SELECT, MODIFY, CREATE TABLE ON SCHEMA examiner_compliance.controls TO `data_engineer`;
  GRANT USE SCHEMA, SELECT, MODIFY, CREATE TABLE ON SCHEMA examiner_compliance.features TO `data_engineer`;
  GRANT USE SCHEMA, SELECT, MODIFY, CREATE TABLE, CREATE MODEL ON SCHEMA examiner_compliance.ml TO `data_engineer`;
  GRANT USE SCHEMA, SELECT, MODIFY, CREATE TABLE ON SCHEMA examiner_compliance.serving TO `data_engineer`;
  GRANT USE SCHEMA, SELECT, MODIFY, CREATE TABLE ON SCHEMA examiner_compliance.monitoring TO `data_engineer`;
  GRANT USE SCHEMA, SELECT, MODIFY, CREATE TABLE, CREATE FUNCTION ON SCHEMA examiner_compliance.reference TO `data_engineer`;
  GRANT READ VOLUME, WRITE VOLUME ON VOLUME examiner_compliance.reference.landing TO `data_engineer`;
  GRANT USE CATALOG ON CATALOG examiner_compliance TO `compliance_analyst`;
  GRANT USE SCHEMA, SELECT ON SCHEMA examiner_compliance.silver TO `compliance_analyst`;
  GRANT USE SCHEMA, SELECT ON SCHEMA examiner_compliance.gold TO `compliance_analyst`;
  GRANT USE SCHEMA, SELECT ON SCHEMA examiner_compliance.serving TO `compliance_analyst`;
  REVOKE ALL PRIVILEGES ON SCHEMA examiner_compliance.bronze FROM `compliance_analyst`;
  GRANT USE CATALOG ON CATALOG examiner_compliance TO `compliance_manager`;
  GRANT USE SCHEMA, SELECT ON SCHEMA examiner_compliance.silver TO `compliance_manager`;
  GRANT USE SCHEMA, SELECT ON SCHEMA examiner_compliance.gold TO `compliance_manager`;
  GRANT USE SCHEMA, SELECT ON SCHEMA examiner_compliance.serving TO `compliance_manager`;
  GRANT USE SCHEMA, SELECT ON SCHEMA examiner_compliance.ml TO `compliance_manager`;
  GRANT USE SCHEMA, SELECT ON SCHEMA examiner_compliance.monitoring TO `compliance_manager`;
  GRANT MODIFY ON TABLE examiner_compliance.gold.gold_examiner_summary TO `compliance_manager`;
  REVOKE ALL PRIVILEGES ON SCHEMA examiner_compliance.bronze FROM `compliance_manager`;
  GRANT USE CATALOG ON CATALOG examiner_compliance TO `examiner_agent_sp`;
  GRANT USE SCHEMA, SELECT ON SCHEMA examiner_compliance.gold TO `examiner_agent_sp`;
  GRANT USE SCHEMA, SELECT ON SCHEMA examiner_compliance.ml TO `examiner_agent_sp`;
  GRANT USE SCHEMA ON SCHEMA examiner_compliance.serving TO `examiner_agent_sp`;
  GRANT SELECT ON TABLE examiner_compliance.serving.v_agent_control_catalogue TO `examiner_agent_sp`;
  GRANT SELECT ON TABLE examiner_compliance.serving.v_agent_compliance_issues TO `examiner_agent_sp`;
  GRANT SELECT ON TABLE examiner_compliance.serving.policy_chunks TO `examiner_agent_sp`;
  REVOKE ALL PRIVILEGES ON SCHEMA examiner_compliance.bronze FROM `examiner_agent_sp`;
  REVOKE ALL PRIVILEGES ON SCHEMA examiner_compliance.silver FROM `examiner_agent_sp`;
```

Reading: every governance section is applied except the GRANTs. Unity Catalog grants only to
account-level groups; Free Edition can create only workspace-local groups, so the GRANTs are
**Designed** (ADR-030, `docs/governance.md` §3–4). Unity Catalog is deny-by-default, so no other
principal has access to the catalog.

## §5 Column masks on PII (ADR-029)

What each reader sees (`reference.pii_mask_preview`, same rule as the mask, on `customer_name`):

| value_you_see (pipeline identity) | value_other_reader_sees |
|---|---|
| Emerson Kingsley | \*\*\*MASKED\*\*\* |
| Casey Garnier | \*\*\*MASKED\*\*\* |
| Casey Garnier | \*\*\*MASKED\*\*\* |

| value_you_see (pipeline identity) | value_pii_reader_sees |
|---|---|
| Emerson Kingsley | Emerson Kingsley |
| Casey Garnier | Casey Garnier |
| Casey Garnier | Casey Garnier |

(Synthetic names.)

The masks keep the Silver MERGE idempotent:
```
silver_customer_account: MERGE after the mask -> inserted=0, updated=0  OK
silver_employee_access: MERGE after the mask -> inserted=0, updated=0  OK
```

Evidence versions after the masks:
```
DESCRIBE HISTORY on masked silver_employee_access: version 71  OK (04 lineage_ref)
Time travel on the masked table: refused, as documented -> [COLUMN_MASKS_FEATURE_NOT_SUPPORTED.TIME_TRAVEL] Column mask policies for `examiner_compliance`.`silver`.`silver_employee_access` are not supported: Time travel
EVD-10025-01 lineage -> Bronze row ACR-88267 (EMP-1033, PAYMENTS-HUB, batch IAM-20261130-01)  OK
Time travel on examiner_compliance.gold.gold_compliance_evidence: version 3 (last MERGE by 04) has 159 rows; version 69 (now, after 08's comments and tags) has 159 rows  OK
```

Reading: Databricks does not support time travel on a table with a column mask. The record-level
lineage resolves through insert-only Bronze (`hash=` in `lineage_ref`), and time travel runs on the
unmasked Gold evidence table. The high current version comes from 08's comment and tag statements
(metadata-only versions).

## §6 Audit — `system.access.audit` (readable in Free Edition)

First 14 of the 20 rows shown (Unity Catalog events on the catalog from this 08 run):

| event_time (UTC) | user_email | service_name | action_name | object | status_code |
|---|---|---|---|---|---|
| 2026-11-29T17:46:42.225 | `<workspace user>` | unityCatalog | getTable | examiner_compliance.gold.gold_compliance_evidence | 200 |
| 2026-11-29T17:46:42.083 | `<workspace user>` | unityCatalog | getTable | examiner_compliance.gold.gold_compliance_evidence | 200 |
| 2026-11-29T17:46:40.327 | `<workspace user>` | unityCatalog | getTable | examiner_compliance.silver.silver_employee_access | 200 |
| 2026-11-29T17:46:40.143 | `<workspace user>` | unityCatalog | getTable | examiner_compliance.silver.silver_employee_access | 200 |
| 2026-11-29T17:46:38.151 | `<workspace user>` | unityCatalog | updateTables | examiner_compliance.silver.silver_employee_access | 200 |
| 2026-11-29T17:46:33.990 | `<workspace user>` | unityCatalog | generateTemporaryTableCredential | examiner_compliance.silver.silver_employee_access | 200 |
| 2026-11-29T17:46:33.144 | `<workspace user>` | unityCatalog | getTable | examiner_compliance.silver.silver_employee_access | 200 |
| 2026-11-29T17:46:31.866 | `<workspace user>` | unityCatalog | updateTables | examiner_compliance.silver.silver_customer_account | 200 |
| 2026-11-29T17:46:27.634 | `<workspace user>` | unityCatalog | generateTemporaryTableCredential | examiner_compliance.silver.silver_customer_account | 200 |
| 2026-11-29T17:46:26.707 | `<workspace user>` | unityCatalog | getTable | examiner_compliance.silver.silver_customer_account | 200 |
| 2026-11-29T17:46:23.568 | `<workspace user>` | unityCatalog | getTable | examiner_compliance.silver.silver_customer_account | 200 |
| 2026-11-29T17:46:22.970 | `<workspace user>` | unityCatalog | updateTables | examiner_compliance.monitoring.pipeline_runs | 200 |
| 2026-11-29T17:46:22.810 | `<workspace user>` | unityCatalog | getTable | examiner_compliance.monitoring.pipeline_runs | 200 |
| 2026-11-29T17:46:22.501 | `<workspace user>` | unityCatalog | updateTables | examiner_compliance.monitoring.pipeline_runs | 200 |

## §7 Summary

```
gold_compliance_dashboard: 34 rows (2026-10, 2026-11) · model_metrics: 1 versions, champion v1 · views: 17
governance: 281 statements applied, 33 Designed · GRANTs: Designed · masks: 4 columns · audit: Implemented (system.access.audit)
```
