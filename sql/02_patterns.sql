-- Matches the laundering attempts from jobs/parse_patterns.py to transaction IDs.
-- The source files share no ID, so rows match on time, accounts, currency, format and amount.

DROP TABLE IF EXISTS patterns_raw;

CREATE EXTERNAL TABLE patterns_raw (
  attempt_id         string,
  pattern_type       string,
  detail             string,
  ts_raw             string,
  from_bank          string,
  from_account       string,
  to_bank            string,
  to_account         string,
  amount_received    string,
  receiving_currency string,
  amount_paid        string,
  payment_currency   string,
  payment_format     string,
  is_laundering      string
)
ROW FORMAT SERDE 'org.apache.hadoop.hive.serde2.OpenCSVSerde'
LOCATION 's3://${AML_BUCKET}/processed/patterns/';

DROP TABLE IF EXISTS pattern_transactions;

-- A transaction listed in two attempts keeps the lower attempt, so later joins do not repeat rows.
-- The raw amount is a float and the cleaned one a decimal, hence the tolerance.
CREATE TABLE pattern_transactions
WITH (format = 'PARQUET', external_location = 's3://${AML_BUCKET}/processed/pattern_transactions/') AS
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
         payment_format
  FROM patterns_raw
),
matched AS (
  SELECT t.transaction_id, p.attempt_id, p.pattern_type, t.txn_ts,
         row_number() OVER (PARTITION BY t.transaction_id ORDER BY p.attempt_id) AS attempt_rank
  FROM parsed p
  JOIN transactions t
    ON t.is_laundering = 1
   AND t.txn_ts = date_parse(p.ts_raw, '%Y/%m/%d %H:%i')
   AND t.from_bank = p.from_bank AND t.from_account = p.from_account
   AND t.to_bank = p.to_bank AND t.to_account = p.to_account
   AND t.payment_currency = p.payment_currency AND t.payment_format = p.payment_format
   AND abs(CAST(t.amount_paid AS double) - p.amount_paid) <= 1e-6 * greatest(1.0, p.amount_paid)
)
SELECT transaction_id, attempt_id, pattern_type, txn_ts
FROM matched
WHERE attempt_rank = 1;
