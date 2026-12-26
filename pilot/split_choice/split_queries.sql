-- The Athena queries behind the choice of split dates. run_local.py does the same in DuckDB.
-- They need the tables from sql/01_transactions.sql and sql/02_patterns.sql.
-- The split itself is built by sql/03_split_and_labels.sql.

-- 1. Per-day rows and positives -> save as daily_counts.csv for choose_cuts.py
SELECT date(t.txn_ts)          AS day,
       count(*)                AS n_rows,
       sum(t.is_laundering)    AS n_pos
FROM transactions t
GROUP BY 1
ORDER BY 1;


-- 2. How long attempts last -> choose the gap G.
--    Take G = ceil(p90 span in days); p95 if you can afford the lost days.
WITH a AS (
  SELECT p.attempt_id, p.pattern_type AS attempt_type,
         date_diff('hour', min(t.txn_ts), max(t.txn_ts)) / 24.0 AS span_days
  FROM pattern_transactions p
  JOIN transactions t ON t.transaction_id = p.transaction_id
  GROUP BY 1, 2
)
SELECT attempt_type,
       count(*) AS attempts,
       round(approx_percentile(span_days, 0.5), 2)  AS p50_days,
       round(approx_percentile(span_days, 0.9), 2)  AS p90_days,
       round(approx_percentile(span_days, 0.95), 2) AS p95_days,
       round(max(span_days), 2)              AS max_days
FROM a
GROUP BY ROLLUP (attempt_type)
ORDER BY attempt_type NULLS LAST;


-- 3. Out-of-order hops: for each laundering txn whose sender also RECEIVED
--    money inside the same attempt, did any of that money arrive first?
--    out_of_order_pct = share of such hops where it did not.
WITH x AS (
  SELECT p.attempt_id, p.pattern_type AS attempt_type, t.transaction_id, t.txn_ts,
         t.from_bank || '|' || t.from_account AS src,
         t.to_bank   || '|' || t.to_account   AS dst
  FROM pattern_transactions p
  JOIN transactions t ON t.transaction_id = p.transaction_id
),
hop AS (
  SELECT o.attempt_type, o.transaction_id,
         max(CASE WHEN i.txn_ts <= o.txn_ts THEN 1 ELSE 0 END) AS has_earlier_inflow
  FROM x o
  JOIN x i ON i.attempt_id = o.attempt_id AND i.dst = o.src
          AND i.transaction_id <> o.transaction_id
  GROUP BY 1, 2
)
SELECT attempt_type,
       count(*) AS relay_hops,
       round(100.0 * sum(1 - has_earlier_inflow) / count(*), 1) AS out_of_order_pct
FROM hop
GROUP BY ROLLUP (attempt_type)
ORDER BY attempt_type NULLS LAST;
