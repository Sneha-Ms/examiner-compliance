"""Bronze -> Silver: types, standard codes, CAD amounts, joins, business rules, lineage.

Pattern for every table:
    silver_df = transform_<table>(bronze_df, ...)     # one row per Bronze row
    merge_latest(silver_df, target, business_key)      # one row per key, latest wins

Rules (data_dictionary.md §1):
- amounts DECIMAL(18,2), timestamps TIMESTAMP (UTC), dates DATE
- statuses mapped to a fixed set (e.g. 'A', 'Active' -> ACTIVE)
- every row keeps lineage: bronze_record_hash, bronze_batch_id, source_file,
  silver_processed_at, is_late_arriving, dq_flags
- date logic uses as_of_date from config, never current_date() (ADR-012)
"""

from __future__ import annotations

from datetime import date

from pyspark.sql import Column, DataFrame, Window
from pyspark.sql import functions as F

# ----------------------------------------------------------------------------
# Code mappings: raw value (after upper-case, trim, spaces -> '_') -> standard value.
# A value that is already standard maps to itself through the default.
# ----------------------------------------------------------------------------
ACCOUNT_STATUS = {"A": "ACTIVE", "D": "DORMANT", "C": "CLOSED"}
TXN_STATUS = {"COMPLETE": "COMPLETED", "POSTED": "COMPLETED", "PEND": "PENDING", "REV": "REVERSED"}
ACCESS_STATUS = {"A": "ACTIVE", "ENABLED": "ACTIVE", "DISABLED": "REVOKED", "R": "REVOKED"}
YES_NO = {"YES": "Y", "TRUE": "Y", "1": "Y", "NO": "N", "FALSE": "N", "0": "N"}
NO_CHANGE: dict = {}

ALLOWED = {
    "account_status": ["ACTIVE", "DORMANT", "CLOSED"],
    "txn_status": ["PENDING", "COMPLETED", "REVERSED", "FAILED"],
    "access_status": ["ACTIVE", "REVOKED"],
    "yes_no": ["Y", "N"],
    "issue_status": ["OPEN", "IN_PROGRESS", "REMEDIATED", "VALIDATED", "CLOSED"],
    "validation_status": ["NOT_STARTED", "IN_PROGRESS", "PASSED", "FAILED"],
    "submission_status": ["SUBMITTED", "PENDING", "NOT_SUBMITTED", "REJECTED"],
    "approval_status": ["APPROVED", "PENDING", "REJECTED"],
}


def normalize(c: Column) -> Column:
    """' In progress ' -> 'IN_PROGRESS'."""
    return F.regexp_replace(F.upper(F.trim(c)), r"[\s\-]+", "_")


def map_code(c: Column, mapping: dict) -> Column:
    """Normalize, then translate codes with a CASE expression (safe in ANSI mode)."""
    n = normalize(c)
    expr = None
    for raw, standard in mapping.items():
        expr = F.when(n == raw, standard) if expr is None else expr.when(n == raw, standard)
    return n if expr is None else expr.otherwise(n)


def flag_if(condition: Column, flag: str) -> Column:
    return F.when(condition, F.lit(flag))


def dq_array(*flags: Column) -> Column:
    """Array of the data-quality flags that are not NULL (warnings, row is kept)."""
    return F.filter(F.array(*flags), lambda x: x.isNotNull()).alias("dq_flags")


def lineage(is_late: Column | None = None) -> list[Column]:
    """Lineage columns that link a Silver row back to its Bronze row."""
    return [
        F.col("record_hash").alias("bronze_record_hash"),
        F.col("batch_id").alias("bronze_batch_id"),
        F.col("source_file"),
        F.current_timestamp().alias("silver_processed_at"),
        (is_late if is_late is not None else F.lit(False)).alias("is_late_arriving"),
    ]


def as_date(c: str) -> Column:
    return F.col(c).cast("date")


# ----------------------------------------------------------------------------
# Generic MERGE: one row per business key, latest version wins
# ----------------------------------------------------------------------------
def merge_latest(df: DataFrame, target: str, keys: list[str]) -> dict:
    """Upsert df into target. Idempotent: a rerun with the same data writes nothing.

    1. Keep the latest row per key. "Latest" = highest bronze_batch_id. Batch IDs are
       <SOURCE>-<yyyymmdd>-<seq>, so they sort in delivery order. record_hash breaks ties.
    2. MERGE on the key:
       - matched and something changed -> UPDATE (a correction or a late update)
       - not matched                    -> INSERT (a new or late-arriving row)
       silver_processed_at is not compared, otherwise every rerun would update every row.
    """
    spark = df.sparkSession
    w = Window.partitionBy(*keys).orderBy(F.col("bronze_batch_id").desc(),
                                          F.col("bronze_record_hash").desc())
    latest = df.withColumn("_rn", F.row_number().over(w)).filter("_rn = 1").drop("_rn")

    if not spark.catalog.tableExists(target):
        latest.limit(0).write.format("delta").saveAsTable(target)

    view = "src_" + target.replace(".", "_")
    latest.createOrReplaceTempView(view)
    on = " AND ".join(f"t.`{k}` = s.`{k}`" for k in keys)
    compare = [c for c in latest.columns if c not in keys and c != "silver_processed_at"]
    changed = " OR ".join(f"NOT (t.`{c}` <=> s.`{c}`)" for c in compare)  # NULL-safe compare
    result = spark.sql(f"""
        MERGE INTO {target} t USING {view} s ON {on}
        WHEN MATCHED AND ({changed}) THEN UPDATE SET *
        WHEN NOT MATCHED THEN INSERT *
    """)
    try:
        row = result.collect()[0]
        return {"inserted": int(row["num_inserted_rows"]), "updated": int(row["num_updated_rows"])}
    except Exception:
        return {"inserted": -1, "updated": -1}


# ----------------------------------------------------------------------------
# Per-table transforms
# ----------------------------------------------------------------------------
def transform_customer_account(bronze: DataFrame, as_of: date) -> DataFrame:
    status = map_code(F.col("account_status"), ACCOUNT_STATUS)
    days_inactive = F.datediff(F.lit(as_of), as_date("last_customer_activity_date"))
    # Business rule: an ACTIVE account with no client activity for >= 365 days is DORMANT.
    derived_dormant = (status == "ACTIVE") & (days_inactive >= 365)
    final_status = F.when(derived_dormant, F.lit("DORMANT")).otherwise(status)
    return bronze.select(
        F.trim("customer_id").alias("customer_id"),
        F.trim("account_id").alias("account_id"),
        F.trim("customer_name").alias("customer_name"),
        as_date("date_of_birth").alias("date_of_birth"),
        F.lower(F.trim("email")).alias("email"),
        normalize(F.col("risk_rating")).alias("risk_rating"),
        normalize(F.col("country_code")).alias("country_code"),
        final_status.alias("account_status"),
        F.col("account_status").alias("account_status_source"),
        as_date("account_open_date").alias("account_open_date"),
        as_date("account_close_date").alias("account_close_date"),
        normalize(F.col("product_type")).alias("product_type"),
        as_date("last_customer_activity_date").alias("last_customer_activity_date"),
        days_inactive.alias("days_since_customer_activity"),
        derived_dormant.alias("is_dormant_derived"),
        *lineage(),
        dq_array(
            flag_if(~status.isin(ALLOWED["account_status"]), "UNMAPPED_ACCOUNT_STATUS"),
            flag_if(F.col("email").isNull(), "MISSING_EMAIL"),
            flag_if(F.col("account_close_date").isNotNull() & (status != "CLOSED"),
                    "CLOSE_DATE_ON_OPEN_ACCOUNT"),
        ),
    )


def transform_transaction(bronze: DataFrame, fx_rates: DataFrame,
                          silver_accounts: DataFrame) -> DataFrame:
    ts = F.col("transaction_timestamp").cast("timestamp")
    tx_date = F.to_date(ts)
    currency = normalize(F.col("currency_code"))
    status = map_code(F.col("status"), TXN_STATUS)
    tx_type = normalize(F.col("transaction_type"))

    fx = fx_rates.select(F.col("currency_code").alias("fx_currency"), "rate_date", "rate_to_cad")
    acct = silver_accounts.select(F.col("account_id").alias("acct_account_id"),
                                  F.col("customer_id").alias("acct_customer_id"),
                                  F.col("account_close_date").alias("acct_close_date"))

    # Late arrival: the row came in a later batch than the first batch that delivered
    # its month. Example: drop 1 delivered November; a November row in drop 2 is late,
    # so the November control tests must be rerun. (Batch IDs sort in delivery order.)
    first_batch_of_month = F.min("batch_id").over(Window.partitionBy(F.date_format("_date", "yyyy-MM")))

    df = (bronze
          .withColumn("_date", tx_date)
          .withColumn("_first_batch", first_batch_of_month)
          .join(fx, (currency == F.col("fx_currency")) & (F.trunc("_date", "MM") == F.col("rate_date")), "left")
          .join(acct, F.trim("account_id") == F.col("acct_account_id"), "left"))

    amount = F.col("amount").cast("decimal(18,2)")
    amount_cad = (amount * F.col("rate_to_cad")).cast("decimal(18,2)")  # rounds half up
    is_orphan = F.col("acct_account_id").isNull()
    is_late = F.col("batch_id") > F.col("_first_batch")

    return df.select(
        F.trim("transaction_id").alias("transaction_id"),
        F.trim("customer_id").alias("customer_id"),
        F.trim("account_id").alias("account_id"),
        ts.alias("transaction_timestamp"),
        F.col("_date").alias("transaction_date"),
        F.date_format("_date", "yyyy-MM").alias("transaction_period"),
        tx_type.alias("transaction_type"),
        amount.alias("amount"),
        currency.alias("currency_code"),
        F.col("rate_to_cad").alias("fx_rate_to_cad"),
        amount_cad.alias("amount_cad"),
        normalize(F.col("country_code")).alias("country_code"),
        normalize(F.col("channel")).alias("channel"),
        status.alias("status"),
        normalize(F.col("source_system")).alias("source_system"),
        F.col("approval_id"),
        F.col("approver_employee_id"),
        F.col("evidence_id"),
        tx_type.isin("CASH_DEPOSIT", "CASH_WITHDRAWAL").alias("is_cash"),
        (normalize(F.col("country_code")) != "CA").alias("is_international"),
        is_orphan.alias("is_orphan"),
        *lineage(is_late),
        dq_array(
            flag_if(F.col("rate_to_cad").isNull(), "MISSING_FX_RATE"),
            flag_if(is_orphan, "ORPHAN_ACCOUNT"),
            flag_if(~is_orphan & (F.trim("customer_id") != F.col("acct_customer_id")),
                    "CUSTOMER_ACCOUNT_MISMATCH"),
            flag_if(F.col("acct_close_date").isNotNull() & (F.col("_date") > F.col("acct_close_date")),
                    "ACTIVITY_AFTER_ACCOUNT_CLOSE"),
            flag_if(~status.isin(ALLOWED["txn_status"]), "UNMAPPED_STATUS"),
        ),
    )


def transform_employee_access(bronze: DataFrame, as_of: date) -> DataFrame:
    status = map_code(F.col("access_status"), ACCESS_STATUS)
    privileged = map_code(F.col("privileged_access_flag"), YES_NO)
    return bronze.select(
        F.trim("access_record_id").alias("access_record_id"),
        F.trim("employee_id").alias("employee_id"),
        F.trim("employee_name").alias("employee_name"),
        F.trim("employee_role").alias("employee_role"),
        F.trim("business_unit").alias("business_unit"),
        normalize(F.col("access_role")).alias("access_role"),
        F.upper(F.trim("application_name")).alias("application_name"),
        status.alias("access_status"),
        as_date("access_granted_date").alias("access_granted_date"),
        as_date("access_review_date").alias("access_review_date"),
        as_date("termination_date").alias("termination_date"),
        privileged.alias("privileged_access_flag"),
        F.trim("manager_id").alias("manager_id"),
        as_date("termination_date").isNotNull().alias("is_terminated"),
        # Business rule input for recertification: age of the last review at as_of_date.
        F.datediff(F.lit(as_of), as_date("access_review_date")).alias("review_age_days"),
        *lineage(),
        dq_array(
            flag_if(F.col("access_review_date").isNull(), "MISSING_REVIEW_DATE"),
            flag_if(~status.isin(ALLOWED["access_status"]), "UNMAPPED_ACCESS_STATUS"),
            flag_if(~privileged.isin(ALLOWED["yes_no"]), "UNMAPPED_PRIVILEGED_FLAG"),
        ),
    )


def transform_regulatory_reporting(bronze: DataFrame, report_calendar: DataFrame,
                                   as_of: date) -> DataFrame:
    report_type = normalize(F.col("report_type"))
    # Same key as reference.report_calendar: LCTR|TXN-50151 or OSFI_LIQUIDITY|2026-11.
    key = F.concat_ws("|", report_type, F.coalesce(F.trim("related_transaction_id"),
                                                   F.trim("reporting_period")))
    cal = report_calendar.select(F.col("expected_report_key").alias("cal_key"), "due_date")
    df = bronze.withColumn("_key", key).join(cal, F.col("_key") == F.col("cal_key"), "left")

    submitted_on = F.to_date(F.col("submission_timestamp").cast("timestamp"))
    days_late = (F.when(submitted_on.isNotNull() & F.col("due_date").isNotNull(),
                        F.greatest(F.datediff(submitted_on, F.col("due_date")), F.lit(0)))
                 .when(F.col("due_date").isNotNull() & (F.lit(as_of) > F.col("due_date")),
                       F.datediff(F.lit(as_of), F.col("due_date")))
                 .otherwise(F.lit(0)))
    submission = map_code(F.col("submission_status"), NO_CHANGE)
    approval = map_code(F.col("approval_status"), NO_CHANGE)

    return df.select(
        F.trim("report_id").alias("report_id"),
        report_type.alias("report_type"),
        F.trim("reporting_period").alias("reporting_period"),
        F.trim("related_transaction_id").alias("related_transaction_id"),
        F.col("reported_amount").cast("decimal(18,2)").alias("reported_amount"),
        submission.alias("submission_status"),
        F.col("submission_timestamp").cast("timestamp").alias("submission_timestamp"),
        approval.alias("approval_status"),
        F.col("cal_key").alias("expected_report_key"),
        F.col("due_date"),
        days_late.cast("int").alias("days_late"),
        *lineage(),
        dq_array(
            flag_if(F.col("cal_key").isNull() & (report_type != "STR"), "NO_CALENDAR_ENTRY"),
            flag_if(~submission.isin(ALLOWED["submission_status"]), "UNMAPPED_SUBMISSION_STATUS"),
            flag_if(~approval.isin(ALLOWED["approval_status"]), "UNMAPPED_APPROVAL_STATUS"),
        ),
    )


def transform_control_catalogue(bronze: DataFrame) -> DataFrame:
    active = map_code(F.col("active_flag"), YES_NO)
    return bronze.select(
        F.trim("control_id").alias("control_id"),
        F.trim("control_name").alias("control_name"),
        normalize(F.col("control_domain")).alias("control_domain"),
        normalize(F.col("severity")).alias("severity"),
        normalize(F.col("test_type")).alias("test_type"),
        F.col("threshold").cast("decimal(9,4)").alias("threshold"),
        normalize(F.col("frequency")).alias("frequency"),
        F.trim("control_owner").alias("control_owner"),
        F.trim("policy_reference").alias("policy_reference"),
        F.trim("remediation_action").alias("remediation_action"),
        active.alias("active_flag"),
        (active == "Y").alias("is_active"),
        *lineage(),
        dq_array(flag_if(~active.isin(ALLOWED["yes_no"]), "UNMAPPED_ACTIVE_FLAG")),
    )


def transform_compliance_issues(bronze: DataFrame, as_of: date) -> DataFrame:
    status = map_code(F.col("issue_status"), NO_CHANGE)
    validation = map_code(F.col("validation_status"), NO_CHANGE)
    target = as_date("target_remediation_date")
    # Overdue: past the target date and not yet VALIDATED or CLOSED (POL-REM-005 §5).
    overdue = (F.lit(as_of) > target) & ~status.isin("VALIDATED", "CLOSED")
    return bronze.select(
        F.trim("issue_id").alias("issue_id"),
        F.trim("control_id").alias("control_id"),
        F.trim("exception_id").alias("exception_id"),
        F.trim("issue_title").alias("issue_title"),
        F.trim("issue_owner").alias("issue_owner"),
        F.trim("business_unit").alias("business_unit"),
        normalize(F.col("severity")).alias("severity"),
        status.alias("issue_status"),
        as_date("opened_date").alias("opened_date"),
        target.alias("target_remediation_date"),
        as_date("actual_remediation_date").alias("actual_remediation_date"),
        validation.alias("validation_status"),
        F.trim("closed_by").alias("closed_by"),
        F.coalesce(overdue, F.lit(False)).alias("is_overdue"),
        F.when(overdue, F.datediff(F.lit(as_of), target)).otherwise(F.lit(0)).alias("days_overdue"),
        *lineage(),
        dq_array(
            flag_if(~status.isin(ALLOWED["issue_status"]), "UNMAPPED_ISSUE_STATUS"),
            flag_if(~validation.isin(ALLOWED["validation_status"]), "UNMAPPED_VALIDATION_STATUS"),
            # Governance check: a CLOSED issue must name the human who closed it (ADR-014).
            flag_if((status == "CLOSED") & F.col("closed_by").isNull(), "CLOSED_WITHOUT_CLOSER"),
        ),
    )
