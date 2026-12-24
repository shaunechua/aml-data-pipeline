-- Train, validation and test periods, and which accounts were illicit in each one.
-- The dates come from infra/settings.ps1, which also feeds jobs/rule_features.args.json.
-- pilot/split_choice/RESULTS.md explains how they were chosen.

DROP TABLE IF EXISTS gbm_split;

-- is_new_attempt marks attempts that began inside their own split. A model cannot have
-- seen any part of those during training.
CREATE TABLE gbm_split
WITH (format = 'PARQUET', external_location = 's3://${AML_BUCKET}/results/q1b/split/') AS
WITH splits (split, first_day, last_day) AS (
  VALUES
    ('train', DATE '${AML_TRAIN_START}', DATE '${AML_TRAIN_END}'),
    ('gap1', DATE '${AML_TRAIN_END}' + INTERVAL '1' DAY, DATE '${AML_VAL_START}' - INTERVAL '1' DAY),
    ('val', DATE '${AML_VAL_START}', DATE '${AML_VAL_END}'),
    ('gap2', DATE '${AML_VAL_END}' + INTERVAL '1' DAY, DATE '${AML_TEST_START}' - INTERVAL '1' DAY),
    ('test', DATE '${AML_TEST_START}', DATE '${AML_TEST_END}'),
    ('tail', DATE '${AML_TEST_END}' + INTERVAL '1' DAY, DATE '9999-12-31')
),
attempts AS (
  SELECT transaction_id, attempt_id, pattern_type,
         min(txn_ts) OVER (PARTITION BY attempt_id) AS attempt_start
  FROM pattern_transactions
)
SELECT t.transaction_id, s.split, t.is_laundering, a.attempt_id, a.pattern_type, a.attempt_start,
       CASE WHEN a.attempt_start >= CAST(s.first_day AS timestamp) THEN 1 ELSE 0 END AS is_new_attempt
FROM transactions t
LEFT JOIN splits s ON CAST(t.transaction_date AS date) BETWEEN s.first_day AND s.last_day
LEFT JOIN attempts a ON a.transaction_id = t.transaction_id;

DROP TABLE IF EXISTS gbm_account_labels;

-- An account is illicit in a period if it sent or received laundering money in that period.
CREATE TABLE gbm_account_labels
WITH (format = 'PARQUET', external_location = 's3://${AML_BUCKET}/results/q1b/account_labels/') AS
WITH periods (period, first_day, last_day) AS (
  VALUES
    ('train', DATE '${AML_TRAIN_START}', DATE '${AML_TRAIN_END}'),
    ('val', DATE '${AML_VAL_START}', DATE '${AML_VAL_END}'),
    ('test', DATE '${AML_TEST_START}', DATE '${AML_TEST_END}'),
    ('test_tail', DATE '${AML_TEST_START}', DATE '9999-12-31')
),
sides AS (
  SELECT transaction_date, from_bank || '|' || from_account AS acct, is_laundering AS sent, 0 AS received
  FROM transactions
  UNION ALL
  SELECT transaction_date, to_bank || '|' || to_account, 0, is_laundering
  FROM transactions
)
SELECT p.period, s.acct, count(*) AS n_txn_sides,
       sum(s.sent) AS n_laund_sent, sum(s.received) AS n_laund_recv,
       CASE WHEN sum(s.sent) + sum(s.received) > 0 THEN 1 ELSE 0 END AS is_illicit
FROM sides s
JOIN periods p ON CAST(s.transaction_date AS date) BETWEEN p.first_day AND p.last_day
GROUP BY p.period, s.acct;
