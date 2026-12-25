-- Of the top 100 cash-out accounts, how many really received laundering money?
WITH top100 AS (
  SELECT acct
  FROM q1_cashout_rank
  WHERE traced_in >= 3
  ORDER BY sink_score DESC, traced_in DESC, acct
  LIMIT 100
),
receivers AS (
  SELECT to_bank || '|' || to_account AS acct, max(is_laundering) AS is_illicit
  FROM transactions
  GROUP BY 1
)
SELECT count_if(t.acct IS NOT NULL) AS ranked_accounts,
       count_if(t.acct IS NOT NULL AND r.is_illicit = 1) AS hits,
       round(100e0 * count_if(t.acct IS NOT NULL AND r.is_illicit = 1)
             / nullif(count_if(t.acct IS NOT NULL), 0), 1) AS precision_pct,
       round(100e0 * sum(r.is_illicit) / count(*), 3) AS base_rate_pct
FROM receivers r
LEFT JOIN top100 t ON t.acct = r.acct;
