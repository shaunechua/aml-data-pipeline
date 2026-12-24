-- Q1: where does suspicious money end up?
--
-- Starts from the flagged transactions in rule_alerts and follows the money forward for up
-- to two more hops, each within 3 days. It then ranks the accounts it reaches. A high
-- sink_score means that traced money arrives and little leaves again.
-- The ranking counts transactions, not amounts, because amounts are in different currencies.
-- Only sql/reports/q1_precision.sql reads the labels.

DROP TABLE IF EXISTS q1_hop0;

CREATE TABLE q1_hop0
WITH (format = 'PARQUET', external_location = 's3://${AML_BUCKET}/results/q1/hop0/') AS
SELECT t.to_bank || '|' || t.to_account AS acct, min(t.txn_ts) AS first_ts, count(*) AS in_txns
FROM v_detect_full t
JOIN rule_alerts r ON r.transaction_id = t.transaction_id
GROUP BY 1;

DROP TABLE IF EXISTS q1_hop1;

CREATE TABLE q1_hop1
WITH (format = 'PARQUET', external_location = 's3://${AML_BUCKET}/results/q1/hop1/') AS
SELECT t.to_bank || '|' || t.to_account AS acct, min(t.txn_ts) AS first_ts, count(*) AS in_txns
FROM v_detect_full t
JOIN q1_hop0 h ON h.acct = t.from_bank || '|' || t.from_account
WHERE t.txn_ts > h.first_ts AND t.txn_ts <= h.first_ts + INTERVAL '3' DAY
  AND t.to_bank || '|' || t.to_account <> h.acct
GROUP BY 1;

DROP TABLE IF EXISTS q1_hop2;

CREATE TABLE q1_hop2
WITH (format = 'PARQUET', external_location = 's3://${AML_BUCKET}/results/q1/hop2/') AS
SELECT t.to_bank || '|' || t.to_account AS acct, min(t.txn_ts) AS first_ts, count(*) AS in_txns
FROM v_detect_full t
JOIN q1_hop1 h ON h.acct = t.from_bank || '|' || t.from_account
WHERE t.txn_ts > h.first_ts AND t.txn_ts <= h.first_ts + INTERVAL '3' DAY
  AND t.to_bank || '|' || t.to_account <> h.acct
GROUP BY 1;

DROP TABLE IF EXISTS q1_cashout_rank;

CREATE TABLE q1_cashout_rank
WITH (format = 'PARQUET', external_location = 's3://${AML_BUCKET}/results/q1/cashout_rank/') AS
WITH reached AS (
  SELECT acct, min(hop) AS min_hop, sum(in_txns) AS traced_in
  FROM (
    SELECT acct, 0 AS hop, in_txns FROM q1_hop0
    UNION ALL SELECT acct, 1, in_txns FROM q1_hop1
    UNION ALL SELECT acct, 2, in_txns FROM q1_hop2
  )
  GROUP BY acct
),
sent AS (
  SELECT from_bank || '|' || from_account AS acct, count(*) AS out_txns,
         sum(CASE WHEN payment_format IN ('Cash', 'Cheque') THEN 1 ELSE 0 END) AS cash_out
  FROM v_detect_full
  GROUP BY 1
)
SELECT r.acct, r.min_hop, r.traced_in,
       coalesce(s.out_txns, 0) AS out_txns,
       coalesce(s.cash_out, 0) AS cash_out,
       CAST(r.traced_in AS double) / (coalesce(s.out_txns, 0) + 1) AS sink_score
FROM reached r
LEFT JOIN sent s ON s.acct = r.acct;
