-- Registers the files from steps/build_graph_features.py. No later step reads this table.
-- It is here so that you can query the graph results in Athena.

DROP TABLE IF EXISTS graph_motifs;

CREATE EXTERNAL TABLE graph_motifs (
  acct string, gather bigint, scatter bigint, chains bigint, loops2 bigint, loops3 bigint
)
PARTITIONED BY (period string)
STORED AS PARQUET
LOCATION 's3://${AML_BUCKET}/results/graph/motifs/';

MSCK REPAIR TABLE graph_motifs;
