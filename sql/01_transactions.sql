-- Registers the Parquet files from jobs/clean_transactions.py as a table.

DROP TABLE IF EXISTS transactions;

CREATE EXTERNAL TABLE transactions (
  transaction_id     string,
  row_num            bigint,
  txn_ts             timestamp,
  from_bank          string,
  from_account       string,
  to_bank            string,
  to_account         string,
  amount_received    decimal(30,8),
  receiving_currency string,
  amount_paid        decimal(30,8),
  payment_currency   string,
  payment_format     string,
  is_laundering      int
)
PARTITIONED BY (transaction_date string)
STORED AS PARQUET
LOCATION 's3://${AML_BUCKET}/processed/transactions/';

MSCK REPAIR TABLE transactions;
