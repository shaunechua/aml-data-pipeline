from datetime import UTC, datetime
from decimal import Decimal

import pytest

pytest.importorskip("pyspark")
from jobs.clean_transactions import (
    RAW_SCHEMA,
    REJECTED_COLS,
    VALID_COLS,
    add_reject_reason,
    add_transaction_ids,
    build_quality_report,
    clean_columns,
    split_valid_and_rejected,
    validate_quality_report,
)


def raw_row(**overrides: str | None) -> tuple[str | None, ...]:
    row: dict[str, str | None] = {
        "timestamp_raw": "2022/09/01 10:15",
        "from_bank": "001",
        "from_account": "A1",
        "to_bank": "002",
        "to_account": "B2",
        "amount_received_raw": "100.50",
        "receiving_currency": "US Dollar",
        "amount_paid_raw": "100.50",
        "payment_currency": "US Dollar",
        "payment_format": "ACH",
        "is_laundering_raw": "0",
    }
    row.update(overrides)
    return tuple(row.values())


def test_add_transaction_ids_numbers_rows_contiguously_across_partitions(spark):
    rows = [raw_row(from_account=f"A{i}") for i in range(6)]
    raw = spark.createDataFrame(spark.sparkContext.parallelize(rows, numSlices=3), RAW_SCHEMA)

    numbered, raw_rows = add_transaction_ids(raw, "HI-SML-")
    result = [(row["from_account"], row["row_num"], row["transaction_id"]) for row in numbered.collect()]

    assert raw_rows == 6
    assert "_pid" not in numbered.columns and "_mid" not in numbered.columns
    assert result == [
        ("A0", 1, "HI-SML-00000001"),
        ("A1", 2, "HI-SML-00000002"),
        ("A2", 3, "HI-SML-00000003"),
        ("A3", 4, "HI-SML-00000004"),
        ("A4", 5, "HI-SML-00000005"),
        ("A5", 6, "HI-SML-00000006"),
    ]


def test_clean_columns_trims_strings_parses_all_timestamp_formats_and_keeps_8_decimals(spark):
    raw = spark.createDataFrame(
        [
            raw_row(
                timestamp_raw="2022/09/01 10:15",
                from_bank=" 001 ",
                receiving_currency=" Bitcoin ",
                amount_received_raw="0.00000001",
                amount_paid_raw="0.00000002",
                is_laundering_raw="1",
            ),
            raw_row(timestamp_raw="2022/09/02 10:15:30"),
            raw_row(timestamp_raw="2022-09-03 10:15:45"),
            raw_row(timestamp_raw="not-a-date", amount_received_raw="bad", is_laundering_raw="yes"),
        ],
        RAW_SCHEMA,
    )
    numbered, _ = add_transaction_ids(raw, "HI-")

    rows = clean_columns(numbered).orderBy("row_num").collect()

    assert rows[0]["from_bank"] == "001"
    assert rows[0]["receiving_currency"] == "Bitcoin"
    assert rows[0]["amount_received"] == Decimal("0.00000001")
    assert rows[0]["amount_paid"] == Decimal("0.00000002")
    assert rows[0]["is_laundering"] == 1
    assert rows[0]["txn_ts"].astimezone(UTC) == datetime(2022, 9, 1, 10, 15, tzinfo=UTC)
    assert rows[0]["transaction_date"] == "2022-09-01"
    assert rows[1]["txn_ts"].astimezone(UTC) == datetime(2022, 9, 2, 10, 15, 30, tzinfo=UTC)
    assert rows[1]["transaction_date"] == "2022-09-02"
    assert rows[2]["txn_ts"].astimezone(UTC) == datetime(2022, 9, 3, 10, 15, 45, tzinfo=UTC)
    assert rows[2]["transaction_date"] == "2022-09-03"
    assert rows[3]["txn_ts"] is None
    assert rows[3]["amount_received"] is None
    assert rows[3]["is_laundering"] is None


def test_add_reject_reason_and_split_assign_first_matching_reason_and_separate_rows(spark):
    raw = spark.createDataFrame(
        [
            raw_row(),
            raw_row(timestamp_raw="bad", is_laundering_raw="9"),
            raw_row(from_account="   "),
            raw_row(amount_paid_raw="abc"),
            raw_row(amount_received_raw="0"),
            raw_row(payment_currency=None),
            raw_row(is_laundering_raw="2"),
        ],
        RAW_SCHEMA,
    )
    numbered, _ = add_transaction_ids(raw, "HI-")
    checked = add_reject_reason(clean_columns(numbered))

    valid, rejected = split_valid_and_rejected(checked)
    rejected_by_row = {row["row_num"]: row["reject_reason"] for row in rejected.collect()}

    assert tuple(valid.columns) == VALID_COLS
    assert tuple(rejected.columns) == REJECTED_COLS
    assert [row["row_num"] for row in valid.collect()] == [1]
    assert rejected_by_row == {
        2: "bad_timestamp",
        3: "missing_bank_or_account",
        4: "amount_not_numeric",
        5: "amount_zero_or_negative",
        6: "missing_currency",
        7: "bad_label",
    }


def test_build_quality_report_reconciles_mixed_and_clean_inputs(spark):
    mixed_raw = spark.createDataFrame(
        [
            raw_row(timestamp_raw="2022/09/01 08:00", is_laundering_raw="1"),
            raw_row(timestamp_raw="2022/09/02 09:00", is_laundering_raw="0"),
            raw_row(amount_paid_raw="-5", is_laundering_raw="1"),
        ],
        RAW_SCHEMA,
    )
    numbered, raw_rows = add_transaction_ids(mixed_raw, "HI-")
    valid, rejected = split_valid_and_rejected(add_reject_reason(clean_columns(numbered)))

    report = build_quality_report(valid, rejected, "raw/test.csv", raw_rows)

    assert report["raw_rows"] == 3
    assert report["valid_rows"] == 2
    assert report["rejected_rows"] == 1
    assert report["rows_reconciled"] is True
    assert report["ids_unique"] is True
    assert report["row_num_range_ok"] is True
    assert report["valid_laundering_rows"] == 1
    assert report["reject_reasons"] == [
        {"reject_reason": "amount_zero_or_negative", "rows": 1, "laundering_rows": 1}
    ]

    clean_raw = spark.createDataFrame([raw_row()], RAW_SCHEMA)
    clean_numbered, clean_rows = add_transaction_ids(clean_raw, "HI-")
    clean_valid, empty_rejected = split_valid_and_rejected(add_reject_reason(clean_columns(clean_numbered)))

    clean_report = build_quality_report(clean_valid, empty_rejected, "raw/clean.csv", clean_rows)

    assert clean_report["rejected_rows"] == 0
    assert clean_report["rows_reconciled"] is True
    assert clean_report["row_num_range_ok"] is True
    assert clean_report["reject_reasons"] == []


@pytest.mark.parametrize("failing_check", ["rows_reconciled", "ids_unique", "row_num_range_ok"])
def test_validate_quality_report_raises_when_any_check_fails(failing_check):
    report: dict[str, object] = {
        "rows_reconciled": True,
        "ids_unique": True,
        "row_num_range_ok": True,
    }
    validate_quality_report(report)

    report[failing_check] = False
    with pytest.raises(ValueError, match=failing_check):
        validate_quality_report(report)
