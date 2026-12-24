-- Registers the files from steps/build_graph_features.py. No later step reads these tables.
-- They are here so that you can query the graph results in Athena.

DROP TABLE IF EXISTS graph_motifs;

CREATE EXTERNAL TABLE graph_motifs (
  acct string, gather bigint, scatter bigint, chains bigint, loops2 bigint, loops3 bigint
)
PARTITIONED BY (period string)
STORED AS PARQUET
LOCATION 's3://${AML_BUCKET}/results/graph/motifs/';

MSCK REPAIR TABLE graph_motifs;

DROP TABLE IF EXISTS graph_schemes;

CREATE EXTERNAL TABLE graph_schemes (
  acct string, scheme_all bigint, size_all bigint, scheme_flagged bigint, size_flagged bigint
)
STORED AS PARQUET
LOCATION 's3://${AML_BUCKET}/results/graph/schemes/';
