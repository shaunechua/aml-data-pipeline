-- Flags suspicious transactions with four simple rules, without looking at the labels.
--
--   fan_in   an account receives from 10 to 50 others in one day
--   fan_out  an account sends to 10 to 50 others in one day
--   chain    A to B to C to D, each hop within 24 hours of the last
--   cycle    A to B to A, or A to B to C to A, with the same time limit
--
-- Accounts above 50 daily counterparties/transfers are excluded across all four rules so
-- high-volume corporate/hub accounts do not flood alerts or blow up path self-joins.
-- In a chain or a cycle, each hop must also pass on 80% to 125% of the money that came in,
-- in the same currency. steps/aml_common/tracer.py uses the same range.

CREATE OR REPLACE VIEW v_detect_full AS
SELECT transaction_id, row_num, txn_ts, from_bank, from_account, to_bank, to_account,
       amount_received, receiving_currency, amount_paid, payment_currency, payment_format,
       transaction_date
FROM transactions;

DROP TABLE IF EXISTS rule_hits_fan;

CREATE TABLE rule_hits_fan
WITH (format = 'PARQUET', external_location = 's3://${AML_BUCKET}/results/rules/fan/') AS
WITH transfers AS (
  SELECT transaction_id, transaction_date,
         from_bank || '|' || from_account AS src, to_bank || '|' || to_account AS dst
  FROM v_detect_full
  WHERE from_bank || '|' || from_account <> to_bank || '|' || to_account
),
fan_in AS (
  SELECT transaction_date, dst AS acct FROM transfers
  GROUP BY 1, 2 HAVING count(DISTINCT src) BETWEEN 10 AND 50
),
fan_out AS (
  SELECT transaction_date, src AS acct FROM transfers
  GROUP BY 1, 2 HAVING count(DISTINCT dst) BETWEEN 10 AND 50
)
SELECT t.transaction_id, 'fan_in' AS rule_name
FROM transfers t JOIN fan_in f ON f.transaction_date = t.transaction_date AND f.acct = t.dst
UNION ALL
SELECT t.transaction_id, 'fan_out' AS rule_name
FROM transfers t JOIN fan_out f ON f.transaction_date = t.transaction_date AND f.acct = t.src;

DROP TABLE IF EXISTS path_edges;

-- Accounts with more than 50 transfers in a day are left out. Joining every pair of their
-- transfers would make the next two queries too large to finish.
CREATE TABLE path_edges
WITH (format = 'PARQUET', external_location = 's3://${AML_BUCKET}/results/rules/path_edges/') AS
WITH transfers AS (
  SELECT transaction_id, transaction_date, txn_ts,
         from_bank || '|' || from_account AS src, to_bank || '|' || to_account AS dst,
         CAST(amount_paid AS double) AS paid, payment_currency AS paid_ccy,
         CAST(amount_received AS double) AS received, receiving_currency AS received_ccy
  FROM v_detect_full
  WHERE from_bank || '|' || from_account <> to_bank || '|' || to_account
),
counted AS (
  SELECT *,
         count(*) OVER (PARTITION BY transaction_date, src) AS src_transfers,
         count(*) OVER (PARTITION BY transaction_date, dst) AS dst_transfers
  FROM transfers
)
SELECT transaction_id, txn_ts, src, dst, paid, paid_ccy, received, received_ccy
FROM counted
WHERE src_transfers <= 50 AND dst_transfers <= 50;

DROP TABLE IF EXISTS path_pairs;

CREATE TABLE path_pairs
WITH (format = 'PARQUET', external_location = 's3://${AML_BUCKET}/results/rules/path_pairs/') AS
SELECT e1.transaction_id AS t1, e2.transaction_id AS t2,
       e1.src AS a, e1.dst AS b, e2.dst AS c,
       e2.txn_ts AS last_ts, e2.received AS last_received, e2.received_ccy AS last_ccy
FROM path_edges e1
JOIN path_edges e2
  ON e2.src = e1.dst
 AND e2.transaction_id <> e1.transaction_id
 AND e2.paid_ccy = e1.received_ccy
 AND e2.txn_ts >= e1.txn_ts AND e2.txn_ts <= e1.txn_ts + INTERVAL '1' DAY
 AND e2.paid BETWEEN 0.8 * e1.received AND 1.25 * e1.received;

DROP TABLE IF EXISTS rule_hits_path;

CREATE TABLE rule_hits_path
WITH (format = 'PARQUET', external_location = 's3://${AML_BUCKET}/results/rules/path/') AS
WITH triples AS (
  SELECT p.t1, p.t2, e.transaction_id AS t3,
         CASE WHEN e.dst = p.a THEN 'cycle' ELSE 'chain' END AS rule_name
  FROM path_pairs p
  JOIN path_edges e
    ON e.src = p.c
   AND e.transaction_id NOT IN (p.t1, p.t2)
   AND e.paid_ccy = p.last_ccy
   AND e.txn_ts >= p.last_ts AND e.txn_ts <= p.last_ts + INTERVAL '1' DAY
   AND e.paid BETWEEN 0.8 * p.last_received AND 1.25 * p.last_received
  WHERE p.a <> p.c AND e.dst <> p.b
)
SELECT DISTINCT transaction_id, rule_name
FROM (
  SELECT t1 AS transaction_id, 'cycle' AS rule_name FROM path_pairs WHERE a = c
  UNION ALL SELECT t2, 'cycle' FROM path_pairs WHERE a = c
  UNION ALL SELECT t1, rule_name FROM triples
  UNION ALL SELECT t2, rule_name FROM triples
  UNION ALL SELECT t3, rule_name FROM triples
);

DROP TABLE IF EXISTS rule_alerts;

CREATE TABLE rule_alerts
WITH (format = 'PARQUET', external_location = 's3://${AML_BUCKET}/results/rules/alerts/') AS
SELECT transaction_id, array_join(array_sort(array_agg(DISTINCT rule_name)), '+') AS rules
FROM (SELECT * FROM rule_hits_fan UNION ALL SELECT * FROM rule_hits_path)
GROUP BY transaction_id;
