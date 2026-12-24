-- How far from the flagged activity do the end points sit?
SELECT min_hop, count(*) AS accounts, sum(traced_in) AS traced_in
FROM q1_cashout_rank
GROUP BY 1
ORDER BY 1;
