-- The 100 most likely cash-out accounts. The limit of 3 keeps one-off receivers out.
SELECT acct, min_hop, traced_in, out_txns, cash_out, round(sink_score, 2) AS sink_score
FROM q1_cashout_rank
WHERE traced_in >= 3
ORDER BY q1_cashout_rank.sink_score DESC, traced_in DESC, acct
LIMIT 100;
