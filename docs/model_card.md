# Model card — Exception risk score

| Item | Value |
|---|---|
| Model | `examiner_compliance.ml.exception_risk_model` (Unity Catalog), alias `champion` |
| Type | Hybrid: transparent rule score (60%) + logistic regression (40%) |
| Version label | `rules-1.0.0 + model-v<n>` (stored on every score row) |
| Owner | Compliance Analytics (prototype owner: Sneha Arora) |
| Code | `src/examiner/scoring/rules.py`, `model.py`, `batch.py`; notebook `05_risk_scoring` |
| Config | `config/scoring.yml` |
| Data | Synthetic only (seed 42). No real customer or employee data. |
| Status | Prototype. Advisory only. Not validated for production use. |

## 1. Purpose

The score ranks open compliance exceptions, so reviewers look at the most important ones first.

- It is **decision support**. It never closes an exception, never changes a status and never
  makes a regulatory determination.
- Every score row has `human_review_required = TRUE`.
- A low score does not hide an exception. All exceptions stay in the review queue; the score
  only sets the order.

## 2. How the score is calculated

```
rule_score  = 100 × Σ(weight × normalized factor)                 0–100, transparent
p_confirm   = P(a reviewer confirms the exception)                 logistic regression
risk_score  = 0.6 × rule_score + 0.4 × 100 × p_confirm
risk_band   = Critical ≥ 80 (P1) · High 60–79 (P2) · Medium 40–59 (P3) · Low < 40 (P4)
floor       = CRITICAL severity → band is never below High
```

The rule score keeps the regulatory logic visible and stable. The model adds what reviewers
learned in the past (which kinds of exceptions they confirmed).

## 3. Features

The same 9 columns are in `features.exception_features` (scoring) and `ml.exception_training_set` (training).

| Feature | Meaning | Rule normalization | Rule weight |
|---|---|---|---|
| `severity_num` | Exception severity, LOW 1 … CRITICAL 4 (highest severity of its sub-rules) | /4 | 0.20 |
| `impact_amount_cad` | Financial or regulatory amount (0 for access exceptions) | log10(x+1)/6, cap 1 | 0.15 |
| `control_criticality_num` | Catalogue severity of the control | /4 | 0.10 |
| `repeat_count_12m` | Earlier periods (last 12 months) with the same control + entity | /3, cap 1 | 0.10 |
| `age_days` | `as_of_date` − date the exception was first created | /60, cap 1 | 0.05 |
| `bu_open_exceptions` | Open exceptions in the same business unit and period | /20, cap 1 | 0.05 |
| `evidence_completeness` | Evidence items found / expected (rule uses 1 − x = evidence gap) | 1 − x | 0.10 |
| `days_overdue` | Days overdue of the linked remediation issue (0 if none) | /30, cap 1 | 0.15 |
| `detection_confidence` | 1.0 for exact rules; 0.8 structuring, 0.9 high-risk geography | — | 0.10 |

## 4. Training approach

- **Data:** `ml.exception_training_set`, 400 synthetic historical exceptions with a reviewer
  outcome (`CONFIRMED` 202 / `DISMISSED` 198). It is generated directly (ADR-015): the label comes
  from a hidden formula plus noise. Repeats, evidence gaps, overdue remediation and severity
  push towards CONFIRMED. The hidden weights differ from the rule weights on purpose.
- **Model:** scikit-learn `Pipeline(StandardScaler, LogisticRegression(C=1.0))`. Logistic regression
  is simple, fast and explainable. The scaler puts all features on one scale, so the coefficients
  can be compared.
- **Split:** stratified train/test split, 75% / 25% (300 / 100 rows), `random_state = 42`.
- **Tracking:** MLflow experiment `/Users/<current user>/examiner_risk_model`. The run logs the
  parameters, the metrics and `coefficients.json`. The model is logged with a signature
  (`infer_signature`) and an input example, and registered in Unity Catalog
  (`mlflow.set_registry_uri("databricks-uc")`) with the alias `champion`.
- **Scoring:** batch, inside the job. The notebook loads `models:/<catalog>.ml.exception_risk_model@champion`
  and scores a small pandas DataFrame (no Spark UDF, no serving endpoint: Free Edition).

## 5. Evaluation (actual results, seed 42)

The same numbers come out with scikit-learn 1.2.2 and 1.9.1.

| Metric | Value | Meaning |
|---|---|---|
| Test ROC AUC | **0.634** | 100 test rows |
| 5-fold CV ROC AUC (train part) | **0.713 ± 0.045** | Steadier estimate; the test set is small |
| Precision@20 | **0.60** | 12 of the 20 highest-scored test exceptions were confirmed (base rate 0.50) |
| Recall@20 | **0.24** | Those 12 are 24% of the 50 confirmed test exceptions |

**Reading the results.** The model ranks better than random, but only moderately. This is
expected: the labels have deliberate noise, and 400 rows is a small sample. That is one reason
the model has only 40% of the final score and the transparent rule score has 60%.

**Coefficients** (standardized features, log-odds per 1 standard deviation; intercept 0.052):

| Feature | Coefficient |
|---|---|
| repeat_count_12m | +0.695 |
| severity_num | +0.555 |
| control_criticality_num | −0.302 |
| evidence_completeness | −0.299 (more complete evidence → less likely confirmed) |
| days_overdue | +0.260 |
| impact_amount_cad | +0.229 |
| age_days | −0.133 |
| detection_confidence | −0.049 |
| bu_open_exceptions | −0.037 |

**Result on the demo data (2026-11, 43 exceptions):** 5 High, 16 Medium, 22 Low.
`EXC-10025` (terminated user EMP-1033 with ADMIN on PAYMENTS-HUB) has the highest score in the
ACCESS domain: rule score 63.7, `p_confirm` 0.735, risk score 67.6, band High (P2). The next ACCESS
exception scores 41.6. The difference comes from the overdue linked issue ISS-301 (32 days),
the evidence gap (no manager attestation), CRITICAL severity and the repeat from 2026-10.

## 6. Explainability

- `top_risk_factors`: the 3 largest weighted rule contributions, in points out of 100, for
  example `["severity: 20.0", "overdue_remediation: 15.0", "control_criticality: 10.0"]` for EXC-10025.
- The rule score is a sum of visible contributions; a reviewer can recompute it by hand.
- The logistic regression coefficients are logged to MLflow (`coefficients.json`) and listed above.
- Every score row stores `rule_score`, `ml_probability` and `model_or_rule_version`, so a score can be
  traced to the exact rule version and model version.

## 7. Limitations

- **Synthetic labels.** The model learns a pattern we wrote ourselves. The metrics show that the
  pipeline works; they say nothing about real reviewer behaviour.
- **Small data.** 400 rows; the test AUC has a wide confidence interval (CV std 0.045).
- **Correlated features.** `severity_num` and `control_criticality_num` are almost the same
  (exception severity is the control severity or one level lower). The model splits their effect,
  so `control_criticality_num` gets a negative coefficient. Do not read single coefficients as causes.
- **Little variance in some features.** `detection_confidence` is 1.0 for every control except
  CTL-TXN-002, so the model learns almost nothing from it. The rule score still uses it.
- **Age.** `age_days` is measured from the first time the engine created the exception. In the
  demo all exceptions are a few days old, so age adds little (weight 0.05).
- **Access exceptions have no amount.** `impact_amount_cad` is 0 for access controls, so their
  risk comes from severity, repeats, evidence gaps and overdue remediation.
- **No calibration step.** `p_confirm` comes straight from the logistic regression. Production would
  check calibration (reliability curve) on real outcomes.
- **Retraining in the job.** The prototype trains in `05_risk_scoring` and moves the `champion`
  alias at once. Production: a separate training job, and a validator moves the alias (see §9).

## 8. False positives and false negatives

- With precision@20 = 0.60, about 8 of the top 20 exceptions would be dismissed by a reviewer.
  This is acceptable for a **ranking** tool, because each exception is still reviewed by a human.
- The bigger risk is a **false negative**: a real issue with a low score. Controls against it:
  - The score never removes an exception from the queue.
  - The CRITICAL floor keeps every CRITICAL exception in the High band or above.
  - 60% of the score is transparent rules with regulatory weights (severity, overdue remediation).
- Exceptions dismissed by reviewers become new training labels in production, so the model can
  learn to reduce noise for each control.

## 9. Human review

- `human_review_required = TRUE` on every row of `ml.exception_risk_scores`.
- Scoring writes only `risk_score` and `risk_band` back to `gold_compliance_exceptions`. It never
  writes `status`. A unit test (`tests/unit/test_no_closure.py`) proves that no engine or scoring
  function can produce `CLOSED` or `VALIDATED`.
- Only a human reviewer changes an exception status or closes a remediation issue
  (`closed_by` holds a human user ID, POL-HRV-007, ADR-014).

## 10. Alignment with OSFI Guideline E-23 (Model Risk Management)

E-23 applies to federally regulated financial institutions from 1 May 2027. The synthetic
policy POL-AI-006 follows its principles.

| E-23 expectation | Prototype | Production design |
|---|---|---|
| Model inventory (owner, purpose, risk rating, version) | UC registered model with versions and alias; this card | Inventory entry; risk rating: low–medium (advisory ranking, human in the loop) |
| Model risk rating drives the level of control | Advisory use only, human review always | Same; rating reviewed each year |
| Data quality and lineage | Features come from Gold tables with record-level lineage; training data in UC | Same + data contracts on feature tables |
| Validation before use | Train/test split, CV AUC, precision/recall@20 logged in MLflow | Independent validation by Model Risk Management before the alias moves to `champion` |
| Explainability | `top_risk_factors`, coefficients, rule contributions | Same + reason codes in the reviewer UI |
| Ongoing monitoring | Metrics per run in MLflow | Lakehouse Monitoring on features and scores (drift, score distribution), outcome tracking (Designed) |
| Change management | `rule_version`, `model-v<n>`, Git history of `scoring.yml` | Pull request + approval; rollback = move the alias back to the previous version |
| Human oversight | Score never decides; `human_review_required = TRUE` | Same |
