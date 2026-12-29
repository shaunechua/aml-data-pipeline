-- Adds corrected timestamps next to the originals. Run steps/fix_timestamps.py first.
-- The corrections come from the labels, so never use txn_ts_fixed as a model feature.
-- No later step reads this view.

DROP TABLE IF EXISTS timestamp_fixes_raw;

CREATE EXTERNAL TABLE timestamp_fixes_raw (
  attempt_id string, pattern_type string, ts_raw string, from_bank string, from_account string,
  to_bank string, to_account string, amount_paid string, payment_currency string,
  payment_format string, fixed_ts string
)
ROW FORMAT SERDE 'org.apache.hadoop.hive.serde2.OpenCSVSerde'
LOCATION 's3://${AML_BUCKET}/processed/timestamp_fixes_raw/'
TBLPROPERTIES ('skip.header.line.count' = '1');

DROP TABLE IF EXISTS timestamp_fixes;

CREATE TABLE timestamp_fixes
WITH (format = 'PARQUET', external_location = 's3://${AML_BUCKET}/processed/timestamp_fixes/') AS
WITH parsed AS (
  SELECT try_cast(attempt_id AS bigint) AS attempt_id,
         pattern_type,
         ts_raw,
         from_bank,
         from_account,
         to_bank,
         to_account,
         try_cast(amount_paid AS double) AS amount_paid,
         payment_currency,
         payment_format,
         fixed_ts
  FROM timestamp_fixes_raw
),
matched AS (
  SELECT t.transaction_id, f.attempt_id, f.pattern_type, t.txn_ts,
         date_parse(f.fixed_ts, '%Y-%m-%d %H:%i:%s') AS txn_ts_fixed,
         row_number() OVER (PARTITION BY t.transaction_id ORDER BY f.attempt_id, f.fixed_ts) AS attempt_rank
  FROM parsed f
  JOIN transactions t
    ON t.is_laundering = 1
   AND t.txn_ts = date_parse(f.ts_raw, '%Y/%m/%d %H:%i')
   AND t.from_bank = f.from_bank AND t.from_account = f.from_account
   AND t.to_bank = f.to_bank AND t.to_account = f.to_account
   AND t.payment_currency = f.payment_currency AND t.payment_format = f.payment_format
   AND abs(CAST(t.amount_paid AS double) - f.amount_paid) <= 1e-6 * greatest(1.0, f.amount_paid)
)
SELECT transaction_id, attempt_id, pattern_type, txn_ts, txn_ts_fixed
FROM matched
WHERE attempt_rank = 1;

CREATE OR REPLACE VIEW v_transactions_fixed AS
SELECT t.*, coalesce(f.txn_ts_fixed, t.txn_ts) AS txn_ts_fixed,
       CASE WHEN f.txn_ts_fixed <> f.txn_ts THEN 1 ELSE 0 END AS ts_fixed_flag
FROM transactions t
LEFT JOIN timestamp_fixes f ON f.transaction_id = t.transaction_id;
