import json
import sys

import pyspark.sql.functions as F
from pyspark.sql import Column, DataFrame, SparkSession
from pyspark.sql.types import StringType, StructField, StructType

RAW_COLS = (
    "timestamp_raw",
    "from_bank",
    "from_account",
    "to_bank",
    "to_account",
    "amount_received_raw",
    "receiving_currency",
    "amount_paid_raw",
    "payment_currency",
    "payment_format",
    "is_laundering_raw",
)
RAW_SCHEMA = StructType([StructField(col, StringType(), True) for col in RAW_COLS])
TRIM_COLS = (
    "from_bank",
    "from_account",
    "to_bank",
    "to_account",
    "receiving_currency",
    "payment_currency",
    "payment_format",
)
TIMESTAMP_FORMATS = (
    "yyyy/MM/dd HH:mm",
    "yyyy/MM/dd HH:mm:ss",
    "yyyy-MM-dd HH:mm:ss",
)
VALID_COLS = (
    "transaction_id",
    "row_num",
    "txn_ts",
    "from_bank",
    "from_account",
    "to_bank",
    "to_account",
    "amount_received",
    "receiving_currency",
    "amount_paid",
    "payment_currency",
    "payment_format",
    "is_laundering",
    "transaction_date",
)
REJECTED_COLS = ("transaction_id", "row_num", "reject_reason", *RAW_COLS)


def read_raw_csv(spark: SparkSession, input_path: str) -> DataFrame:
    # Both account columns are called "Account", so columns are named by position.
    return (
        spark.read.option("header", "true")
        .option("mode", "PERMISSIVE")
        .schema(RAW_SCHEMA)
        .csv(input_path)
    )


def add_transaction_ids(raw: DataFrame, id_prefix: str) -> tuple[DataFrame, int]:
    """Number rows by file position so the same input produces the same IDs."""
    positioned = raw.withColumn("_pid", F.spark_partition_id()).withColumn("_mid", F.monotonically_increasing_id())
    slice_counts = sorted((row["_pid"], row["count"]) for row in positioned.groupBy("_pid").count().collect())
    offset_pairs = []
    running = 0
    for pid, count in slice_counts:
        offset_pairs.extend((F.lit(pid), F.lit(running)))
        running += count
    offset_map = F.create_map(*offset_pairs)
    row_num = offset_map[F.col("_pid")] + (F.col("_mid") - F.shiftleft(F.col("_pid").cast("long"), 33)) + F.lit(1)
    numbered = (
        positioned.withColumn("row_num", row_num)
        .withColumn("transaction_id", F.concat(F.lit(id_prefix), F.lpad(F.col("row_num").cast("string"), 8, "0")))
        .drop("_pid", "_mid")
    )
    return numbered, running


def clean_columns(raw: DataFrame) -> DataFrame:
    # Currencies keep their original spelling so they still match Patterns.txt and the Basel lookup.
    # Amounts use 8 decimal places so small Bitcoin amounts do not round down to 0.00.
    txn_ts = F.coalesce(*(F.try_to_timestamp(F.col("timestamp_raw"), F.lit(fmt)) for fmt in TIMESTAMP_FORMATS))
    cleaned = raw.select(
        "transaction_id",
        "row_num",
        "timestamp_raw",
        "amount_received_raw",
        "amount_paid_raw",
        "is_laundering_raw",
        *(F.trim(col).alias(col) for col in TRIM_COLS),
        txn_ts.alias("txn_ts"),
        F.expr("try_cast(amount_received_raw AS decimal(30,8))").alias("amount_received"),
        F.expr("try_cast(amount_paid_raw AS decimal(30,8))").alias("amount_paid"),
        F.expr("try_cast(is_laundering_raw AS int)").alias("is_laundering"),
    )
    return cleaned.withColumn("transaction_date", F.date_format("txn_ts", "yyyy-MM-dd"))


def is_blank(column_name: str) -> Column:
    return F.col(column_name).isNull() | (F.col(column_name) == "")


def add_reject_reason(transactions: DataFrame) -> DataFrame:
    missing_sender = is_blank("from_bank") | is_blank("from_account")
    missing_receiver = is_blank("to_bank") | is_blank("to_account")
    missing_amount = F.col("amount_received").isNull() | F.col("amount_paid").isNull()
    non_positive_amount = (F.col("amount_received") <= 0) | (F.col("amount_paid") <= 0)
    missing_currency = is_blank("receiving_currency") | is_blank("payment_currency")
    bad_label = F.col("is_laundering").isNull() | ~F.col("is_laundering").isin(0, 1)
    reason = (
        F.when(F.col("txn_ts").isNull(), "bad_timestamp")
        .when(missing_sender | missing_receiver, "missing_bank_or_account")
        .when(missing_amount, "amount_not_numeric")
        .when(non_positive_amount, "amount_zero_or_negative")
        .when(missing_currency, "missing_currency")
        .when(bad_label, "bad_label")
    )
    return transactions.withColumn("reject_reason", reason)


def split_valid_and_rejected(transactions: DataFrame) -> tuple[DataFrame, DataFrame]:
    valid = transactions.filter(F.col("reject_reason").isNull()).select(*VALID_COLS)
    rejected = transactions.filter(F.col("reject_reason").isNotNull()).select(*REJECTED_COLS)
    return valid, rejected


def build_quality_report(
    valid_written: DataFrame,
    rejected_written: DataFrame,
    input_path: str,
    raw_rows: int,
) -> dict[str, object]:
    valid_summary = valid_written.agg(
        F.count("*").alias("rows"),
        F.countDistinct("transaction_id").alias("unique_ids"),
        F.min("row_num").alias("min_row"),
        F.max("row_num").alias("max_row"),
        F.sum("is_laundering").alias("laundering"),
        F.min("txn_ts").alias("first_ts"),
        F.max("txn_ts").alias("last_ts"),
    ).collect()[0]
    rejected_summary = rejected_written.agg(
        F.count("*").alias("rows"),
        F.min("row_num").alias("min_row"),
        F.max("row_num").alias("max_row"),
    ).collect()[0]
    reasons = [
        row.asDict()
        for row in rejected_written.groupBy("reject_reason")
        .agg(
            F.count("*").alias("rows"),
            F.sum(F.when(F.col("is_laundering_raw") == "1", 1).otherwise(0)).alias("laundering_rows"),
        )
        .collect()
    ]
    row_mins = [value for value in (valid_summary["min_row"], rejected_summary["min_row"]) if value is not None]
    row_maxs = [value for value in (valid_summary["max_row"], rejected_summary["max_row"]) if value is not None]
    return {
        "input": input_path,
        "raw_rows": raw_rows,
        "valid_rows": valid_summary["rows"],
        "rejected_rows": rejected_summary["rows"],
        "rows_reconciled": valid_summary["rows"] + rejected_summary["rows"] == raw_rows,
        "valid_unique_ids": valid_summary["unique_ids"],
        "ids_unique": valid_summary["unique_ids"] == valid_summary["rows"],
        "row_num_range_ok": bool(row_mins) and min(row_mins) == 1 and max(row_maxs) == raw_rows,
        "valid_laundering_rows": valid_summary["laundering"],
        "first_timestamp": str(valid_summary["first_ts"]),
        "last_timestamp": str(valid_summary["last_ts"]),
        "reject_reasons": reasons,
    }


QUALITY_CHECKS = ("rows_reconciled", "ids_unique", "row_num_range_ok")


def validate_quality_report(report: dict[str, object]) -> None:
    failed = [check for check in QUALITY_CHECKS if report.get(check) is not True]
    if failed:
        raise ValueError(f"Data quality check failed: {', '.join(failed)}")


def main() -> None:
    # awsglue only exists on Glue, so it is imported here to keep the functions testable locally.
    from awsglue.context import GlueContext
    from awsglue.job import Job
    from awsglue.utils import getResolvedOptions
    from pyspark.context import SparkContext

    args = getResolvedOptions(sys.argv, ["JOB_NAME", "input_path", "output_path", "id_prefix"])
    glue_context = GlueContext(SparkContext.getOrCreate())
    spark = glue_context.spark_session
    job = Job(glue_context)
    job.init(args["JOB_NAME"], args)
    spark.conf.set("spark.sql.session.timeZone", "UTC")
    # Without this, a timestamp with seconds stops the job instead of falling through to the next format.
    spark.conf.set("spark.sql.legacy.timeParserPolicy", "CORRECTED")

    input_path = args["input_path"]
    output_root = args["output_path"].rstrip("/")
    transactions_path = f"{output_root}/transactions/"
    rejected_path = f"{output_root}/rejected/"
    report_path = f"{output_root}/dq_report/"

    print("Input :", input_path)
    print("Output:", output_root)

    raw_csv = read_raw_csv(spark, input_path)
    numbered, raw_rows = add_transaction_ids(raw_csv, args["id_prefix"])
    checked = add_reject_reason(clean_columns(numbered))
    valid, rejected = split_valid_and_rejected(checked)

    (
        valid.repartition("transaction_date")
        .write.mode("overwrite")
        .partitionBy("transaction_date")
        .parquet(transactions_path)
    )
    rejected.write.mode("overwrite").parquet(rejected_path)

    valid_written = spark.read.parquet(transactions_path)
    # Spark cannot work out the columns of an empty folder, which is what a clean input leaves here.
    rejected_written = spark.read.schema(rejected.schema).parquet(rejected_path)
    report = build_quality_report(valid_written, rejected_written, input_path, raw_rows)

    print("============= DATA QUALITY REPORT =============")
    print(json.dumps(report, indent=2, default=str))
    print("===============================================")

    (
        spark.createDataFrame([(json.dumps(report, default=str),)], ["report"])
        .coalesce(1)
        .write.mode("overwrite")
        .text(report_path)
    )
    validate_quality_report(report)
    job.commit()


if __name__ == "__main__":
    main()
