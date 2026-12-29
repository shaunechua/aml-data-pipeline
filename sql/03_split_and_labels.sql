-- Train, validation and test periods, and which accounts were illicit in each one.
-- The dates come from infra/datasets.json (via infra/settings.env), which also feeds jobs/rule_features.args.json.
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
-- pos_group marks whether an illicit account's schemes all started after training ('new'),
-- straddled training ('old'), or had no match in Patterns.txt ('none').
CREATE TABLE gbm_account_labels
WITH (format = 'PARQUET', external_location = 's3://${AML_BUCKET}/results/q1b/account_labels/') AS
WITH periods (period, first_day, last_day) AS (
  VALUES
    ('train', DATE '${AML_TRAIN_START}', DATE '${AML_TRAIN_END}'),
    ('val', DATE '${AML_VAL_START}', DATE '${AML_VAL_END}'),
    ('test', DATE '${AML_TEST_START}', DATE '${AML_TEST_END}')
),
sides AS (
  SELECT transaction_date, from_bank || '|' || from_account AS acct, is_laundering AS sent, 0 AS received
  FROM transactions
  UNION ALL
  SELECT transaction_date, to_bank || '|' || to_account, 0, is_laundering
  FROM transactions
),
acct_schemes AS (
  SELECT acct, min(attempt_start) AS first_attempt_start
  FROM (
    SELECT t.from_bank || '|' || t.from_account AS acct, g.attempt_start
    FROM gbm_split g
    JOIN transactions t ON t.transaction_id = g.transaction_id
    WHERE g.attempt_start IS NOT NULL
    UNION ALL
    SELECT t.to_bank || '|' || t.to_account AS acct, g.attempt_start
    FROM gbm_split g
    JOIN transactions t ON t.transaction_id = g.transaction_id
    WHERE g.attempt_start IS NOT NULL
  )
  GROUP BY acct
)
SELECT p.period, s.acct, count(*) AS n_txn_sides,
       sum(s.sent) AS n_laund_sent, sum(s.received) AS n_laund_recv,
       CASE WHEN sum(s.sent) + sum(s.received) > 0 THEN 1 ELSE 0 END AS is_illicit,
       CASE WHEN sum(s.sent) + sum(s.received) = 0 THEN ''
            WHEN a.first_attempt_start IS NULL THEN 'none'
            WHEN a.first_attempt_start >= CAST(DATE '${AML_TRAIN_END}' + INTERVAL '1' DAY AS timestamp) THEN 'new'
            ELSE 'old' END AS pos_group
FROM sides s
JOIN periods p ON CAST(s.transaction_date AS date) BETWEEN p.first_day AND p.last_day
LEFT JOIN acct_schemes a ON a.acct = s.acct
GROUP BY p.period, s.acct, a.first_attempt_start;
