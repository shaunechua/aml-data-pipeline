-- Corridors grouped by scope and by Basel score band.
WITH c AS (
  SELECT *,
         CASE WHEN from_country = 'Crypto (no country)' OR to_country = 'Crypto (no country)' THEN 'involves crypto'
              WHEN from_country = to_country THEN 'domestic'
              ELSE 'cross-border' END AS scope,
         CASE WHEN from_basel_score IS NULL THEN 'no score'
              WHEN from_basel_score < 4.0 THEN '1 low (<4.0)'
              WHEN from_basel_score < 5.0 THEN '2 medium (4.0-4.99)'
              ELSE '3 high (>=5.0)' END AS origin_band,
         CASE WHEN to_basel_score IS NULL THEN 'no score'
              WHEN to_basel_score < 4.0 THEN '1 low (<4.0)'
              WHEN to_basel_score < 5.0 THEN '2 medium (4.0-4.99)'
              ELSE '3 high (>=5.0)' END AS destination_band
  FROM q2_corridors
)
SELECT 'scope' AS dimension, scope AS grp, sum(txns) AS txns, sum(laundering) AS laundering,
       sum(flagged) AS flagged, sum(caught) AS caught
FROM c GROUP BY 1, 2
UNION ALL
SELECT 'origin Basel band', origin_band, sum(txns), sum(laundering), sum(flagged), sum(caught)
FROM c GROUP BY 1, 2
UNION ALL
SELECT 'destination Basel band', destination_band, sum(txns), sum(laundering), sum(flagged), sum(caught)
FROM c GROUP BY 1, 2
ORDER BY 1, 2;
