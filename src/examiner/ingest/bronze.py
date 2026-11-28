"""Landing files -> Bronze Delta tables.

Steps for every dataset (the same code for batch and streaming):
1. Read the raw files with an explicit schema: every business column is STRING.
   Bronze keeps the data as the source sent it; Silver does the typing.
2. Add metadata: ingestion_timestamp, batch_id (from the file name), source_file,
   source_system, record_hash.
3. Validate: required columns present, typed columns parse (try_cast).
   Bad rows -> bronze.bronze_quarantine with an error_reason. Good rows continue.
4. MERGE good rows on record_hash (insert only). An exact duplicate has the same hash,
   so it is never inserted twice. A rerun inserts nothing (idempotent).

Transactions use Auto Loader (cloudFiles) with trigger(availableNow=True): the stream
reads only new files, processes them, then stops (ADR-011). The checkpoint remembers
which files are done, so drop 2 adds only the new rows.
"""

from __future__ import annotations

import os

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql.types import StringType, StructField, StructType

from ..schemas import DATASETS
from .hashing import record_hash_col

QUARANTINE_TABLE = "bronze_quarantine"


def bronze_table_name(dataset: str) -> str:
    return f"bronze_{dataset}"


def string_schema(columns: list[str]) -> StructType:
    """All business columns as STRING, so a bad value never breaks the read."""
    return StructType([StructField(c, StringType(), True) for c in columns])


# ----------------------------------------------------------------------------
# 1 + 2: raw columns and metadata
# ----------------------------------------------------------------------------
def with_metadata(raw: DataFrame, dataset: str) -> DataFrame:
    """Add the Bronze metadata columns to a raw read (batch or stream).

    The raw read must include the hidden _metadata column (file path and name).
    """
    spec = DATASETS[dataset]
    df = raw
    if "_rescued_data" not in df.columns:  # Databricks adds it; plain Spark does not
        df = df.withColumn("_rescued_data", F.lit(None).cast("string"))

    df = df.select(
        *[F.col(c) for c in spec["columns"]],
        F.col("_rescued_data"),
        F.current_timestamp().alias("ingestion_timestamp"),
        # File names are batch IDs, e.g. CORE-20261130-01.json -> CORE-20261130-01
        F.regexp_extract(F.col("_metadata.file_name"), r"^(.+)\.(csv|json)$", 1).alias("batch_id"),
        F.col("_metadata.file_path").alias("source_file"),
    )
    if spec["source_system"] is not None:  # transactions carry their own source_system
        df = df.withColumn("source_system", F.lit(spec["source_system"]))
    return df.withColumn("record_hash", record_hash_col(spec["columns"]))


# ----------------------------------------------------------------------------
# 3: validation
# ----------------------------------------------------------------------------
def error_reason_col(dataset: str):
    """NULL for a good row; otherwise a text such as 'MISSING:amount; INVALID_DATE:dob'."""
    spec = DATASETS[dataset]
    checks = []
    for c in spec["required"]:
        checks.append(F.when(F.col(c).isNull() | (F.trim(F.col(c)) == ""), F.lit(f"MISSING:{c}")))
    for c, spark_type in spec["typed"].items():
        kind = spark_type.split("(")[0]  # DECIMAL(18,2) -> DECIMAL
        parsed = F.expr(f"try_cast(`{c}` AS {spark_type})")
        checks.append(F.when(F.col(c).isNotNull() & parsed.isNull(), F.lit(f"INVALID_{kind}:{c}")))
    checks.append(F.when(F.col("_rescued_data").isNotNull(), F.lit("RESCUED_DATA")))
    reason = F.concat_ws("; ", *checks)  # concat_ws skips the NULL checks
    return F.when(reason == "", F.lit(None)).otherwise(reason)


def split_good_bad(df: DataFrame, dataset: str) -> tuple[DataFrame, DataFrame]:
    """Return (good rows, quarantine rows)."""
    spec = DATASETS[dataset]
    checked = df.withColumn("error_reason", error_reason_col(dataset))
    good = checked.filter(F.col("error_reason").isNull()).drop("error_reason")
    bad = checked.filter(F.col("error_reason").isNotNull()).select(
        F.lit(bronze_table_name(dataset)).alias("source_table"),
        F.to_json(F.struct(*[F.col(c) for c in spec["columns"]])).alias("raw_payload"),
        "error_reason", "source_file", "batch_id", "ingestion_timestamp", "record_hash",
    )
    return good, bad


# ----------------------------------------------------------------------------
# 4: idempotent MERGE
# ----------------------------------------------------------------------------
def merge_insert_new(df: DataFrame, target: str, keys: list[str]) -> int:
    """Insert rows whose key is not in the target yet. Returns rows inserted.

    - dropDuplicates removes exact duplicates inside the same file/batch.
    - MERGE ... WHEN NOT MATCHED skips rows that an earlier run already loaded.
    """
    spark = df.sparkSession
    df = df.dropDuplicates(keys)
    if not spark.catalog.tableExists(target):
        df.limit(0).write.format("delta").saveAsTable(target)  # create an empty table

    view = "src_" + target.replace(".", "_")
    df.createOrReplaceTempView(view)
    on = " AND ".join(f"t.{k} = s.{k}" for k in keys)
    result = spark.sql(f"MERGE INTO {target} t USING {view} s ON {on} WHEN NOT MATCHED THEN INSERT *")
    return _inserted(result)


def _inserted(merge_result: DataFrame) -> int:
    """MERGE returns one row of metrics on Databricks and Delta OSS."""
    try:
        return int(merge_result.collect()[0]["num_inserted_rows"])
    except Exception:  # metrics not available: not a reason to fail the load
        return -1


def write_bronze(df: DataFrame, dataset: str, catalog: str) -> dict:
    """Validate, quarantine and MERGE one DataFrame (one file read or one micro-batch)."""
    good, bad = split_good_bad(df, dataset)
    target = f"{catalog}.bronze.{bronze_table_name(dataset)}"
    quarantine = f"{catalog}.bronze.{QUARANTINE_TABLE}"
    inserted = merge_insert_new(good, target, ["record_hash"])
    quarantined = merge_insert_new(bad, quarantine, ["source_table", "record_hash"])
    return {"inserted": inserted, "quarantined": quarantined}


# ----------------------------------------------------------------------------
# Batch path (customer_account, employee_access, regulatory_reporting, GRC files)
# ----------------------------------------------------------------------------
def read_batch(spark: SparkSession, landing_path: str, dataset: str) -> DataFrame:
    spec = DATASETS[dataset]
    return (spark.read.format("csv")
            .option("header", "true")
            .option("rescuedDataColumn", "_rescued_data")  # Databricks: keeps malformed fields
            .schema(string_schema(spec["columns"]))
            .load(os.path.join(landing_path, spec["folder"]))
            .select("*", "_metadata"))


def load_batch_dataset(spark: SparkSession, cfg: dict, dataset: str) -> dict:
    """Read every file in the dataset folder and MERGE. Rerun-safe."""
    raw = read_batch(spark, cfg["landing_path"], dataset)
    df = with_metadata(raw, dataset)
    counts = write_bronze(df, dataset, cfg["catalog"])
    counts["read"] = df.count()
    return counts


# ----------------------------------------------------------------------------
# Streaming path (transactions): Auto Loader + foreachBatch + availableNow
# ----------------------------------------------------------------------------
def _ship_package_by_value() -> None:
    """On serverless, foreachBatch runs our function in another Python process.
    That process may not see the repo folder, so we ask cloudpickle to send the
    code of the examiner package together with the function."""
    try:
        from pyspark import cloudpickle

        import examiner
        cloudpickle.register_pickle_by_value(examiner)
    except Exception:  # older client: the function is still sent, imports may need the path
        pass


def load_transactions_stream(spark: SparkSession, cfg: dict, use_auto_loader: bool = True) -> None:
    """Process new transaction files once, then stop (availableNow).

    use_auto_loader=False uses the plain Spark file stream (local tests only;
    Auto Loader exists on Databricks only).
    """
    dataset = "transaction"
    spec = DATASETS[dataset]
    catalog = cfg["catalog"]
    reader = spark.readStream.schema(string_schema(spec["columns"]))
    if use_auto_loader:
        reader = (reader.format("cloudFiles")
                  .option("cloudFiles.format", "json")
                  .option("rescuedDataColumn", "_rescued_data"))
    else:
        reader = reader.format("json")
    raw = reader.load(os.path.join(cfg["landing_path"], spec["folder"])).select("*", "_metadata")
    stream = with_metadata(raw, dataset)

    def process_micro_batch(batch_df: DataFrame, batch_number: int) -> None:
        # Same validation + MERGE as the batch path. MERGE makes a retried batch safe.
        write_bronze(batch_df, dataset, catalog)

    _ship_package_by_value()
    query = (stream.writeStream
             .foreachBatch(process_micro_batch)
             .option("checkpointLocation", os.path.join(cfg["checkpoint_path"], "bronze_transaction"))
             .trigger(availableNow=True)
             .start())
    query.awaitTermination()
