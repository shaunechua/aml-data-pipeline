-- Q2: which money corridors are risky?
-- A corridor is the sending bank's country and the receiving bank's country. The data has no
-- country column, so the country comes from the bank name ("China Bank #561").

DROP TABLE IF EXISTS accounts_raw;

CREATE EXTERNAL TABLE accounts_raw (
  bank_name string, bank_id string, account_number string, entity_id string, entity_name string
)
ROW FORMAT SERDE 'org.apache.hadoop.hive.serde2.OpenCSVSerde'
LOCATION 's3://${AML_BUCKET}/raw/${AML_DATASET}/accounts/'
TBLPROPERTIES ('skip.header.line.count' = '1');

DROP TABLE IF EXISTS basel_scores;

CREATE EXTERNAL TABLE basel_scores (
  bank_country string, basel_score string, basel_source_year string
)
ROW FORMAT SERDE 'org.apache.hadoop.hive.serde2.OpenCSVSerde'
LOCATION 's3://${AML_BUCKET}/reference/basel_scores/'
TBLPROPERTIES ('skip.header.line.count' = '1');

DROP TABLE IF EXISTS bank_country;

-- "Crytpo" is a typo in the source data.
CREATE TABLE bank_country
WITH (format = 'PARQUET', external_location = 's3://${AML_BUCKET}/results/q2/bank_country/') AS
WITH banks AS (
  SELECT try_cast(bank_id AS bigint) AS bank_id, min(bank_name) AS bank_name, count(*) AS accounts,
         min(CASE
           WHEN regexp_like(bank_name, '^(Crytpo|Crypto) Bank') THEN 'Crypto (no country)'
           WHEN regexp_like(bank_name, '^.+ Bank #[0-9]+$') THEN regexp_extract(bank_name, '^(.+) Bank #[0-9]+$', 1)
           ELSE 'United States'
         END) AS bank_country
  FROM accounts_raw
  GROUP BY 1
)
SELECT b.bank_id, b.bank_name, b.bank_country, b.accounts,
       try_cast(s.basel_score AS double) AS basel_score,
       try_cast(s.basel_source_year AS integer) AS basel_source_year
FROM banks b
LEFT JOIN basel_scores s ON s.bank_country = b.bank_country;

DROP TABLE IF EXISTS q2_corridors;

CREATE TABLE q2_corridors
WITH (format = 'PARQUET', external_location = 's3://${AML_BUCKET}/results/q2/corridors/') AS
SELECT f.bank_country AS from_country, t.bank_country AS to_country,
       count(*) AS txns,
       sum(x.is_laundering) AS laundering,
       count(r.transaction_id) AS flagged,
       count_if(r.transaction_id IS NOT NULL AND x.is_laundering = 1) AS caught,
       min(f.basel_score) AS from_basel_score, min(f.basel_source_year) AS from_basel_year,
       min(t.basel_score) AS to_basel_score, min(t.basel_source_year) AS to_basel_year
FROM transactions x
JOIN bank_country f ON f.bank_id = try_cast(x.from_bank AS bigint)
JOIN bank_country t ON t.bank_id = try_cast(x.to_bank AS bigint)
LEFT JOIN rule_alerts r ON r.transaction_id = x.transaction_id
GROUP BY 1, 2;
