"""Run the local SQL, graph and model steps after the three Spark jobs.

Keep demo results in data/local so the dashboard's HI-Medium files stay intact.
"""
import os
import subprocess
import sys
from pathlib import Path

import duckdb

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from jobs.parse_patterns import parse  # noqa: E402
from local.athena import run_sql, settings  # noqa: E402

DATASET = "HI-Small"
RAW = ROOT / "data" / "raw"
BUCKET = ROOT / "data" / "local"
SPARK_OUTPUT = Path(os.environ.get("SPARK_OUTPUT", BUCKET))
RULE_FEATURES = SPARK_OUTPUT / "results" / "rule-features" / "q1"
REPORTS = ("q1_top100", "q1_hops", "q1_precision", "q2_summary")


def load_external_tables(con: duckdb.DuckDBPyConnection, patterns: Path) -> None:
    """The tables that Athena reads straight from files in S3."""
    con.execute(
        "CREATE TABLE transactions AS SELECT * FROM "
        "read_parquet($path, hive_partitioning = true, hive_types_autocast = false)",
        {"path": str(SPARK_OUTPUT / "processed" / "transactions" / "*" / "*.parquet")},
    )
    con.execute(
        """CREATE TABLE patterns_raw AS SELECT * FROM read_csv($path, header = false, columns = {
            'attempt_id': 'VARCHAR', 'pattern_type': 'VARCHAR', 'detail': 'VARCHAR', 'ts_raw': 'VARCHAR',
            'from_bank': 'VARCHAR', 'from_account': 'VARCHAR', 'to_bank': 'VARCHAR', 'to_account': 'VARCHAR',
            'amount_received': 'VARCHAR', 'receiving_currency': 'VARCHAR', 'amount_paid': 'VARCHAR',
            'payment_currency': 'VARCHAR', 'payment_format': 'VARCHAR', 'is_laundering': 'VARCHAR'})""",
        {"path": str(patterns)},
    )
    con.execute(
        """CREATE TABLE accounts_raw AS SELECT * FROM read_csv($path, header = true, columns = {
            'bank_name': 'VARCHAR', 'bank_id': 'VARCHAR', 'account_number': 'VARCHAR',
            'entity_id': 'VARCHAR', 'entity_name': 'VARCHAR'})""",
        {"path": str(RAW / f"{DATASET}_accounts.csv")},
    )
    con.execute(
        "CREATE TABLE basel_scores AS SELECT * FROM read_csv($path, header = true, all_varchar = true)",
        {"path": str(ROOT / "sql" / "reference" / "basel_scores.csv")},
    )


def run_step(script: str, **options: Path) -> None:
    flags = [part for name, value in options.items() for part in (f"--{name.replace('_', '-')}", str(value))]
    print(f"=== {script}", flush=True)
    subprocess.run(  # noqa: S603 - the arguments are the paths above
        [sys.executable, str(ROOT / "steps" / script), *flags], check=True
    )


def main() -> None:
    for job, path in (
        ("clean_transactions", SPARK_OUTPUT / "processed" / "transactions"),
        ("rule_features", RULE_FEATURES / "edges"),
        ("rule_taint", RULE_FEATURES / "features"),
    ):
        if not any(path.glob("*/*.parquet")):
            sys.exit(f"No Parquet files under {path}. Run {job} first (see README.md).")

    rows, counts = parse((RAW / f"{DATASET}_Patterns.txt").read_text(encoding="utf-8"))
    print(f"=== parse_patterns\n{counts}")
    patterns = BUCKET / "processed" / "patterns" / "patterns.csv"
    patterns.parent.mkdir(parents=True, exist_ok=True)
    patterns.write_text(rows, encoding="utf-8", newline="\n")

    values = settings(DATASET)
    con = duckdb.connect()
    load_external_tables(con, patterns)
    for name in (
        "01_transactions", "02_patterns", "03_split_and_labels",
        "05_rule_alerts", "06_q1_cashout", "07_q2_corridors",
    ):
        print(f"=== sql/{name}.sql", flush=True)
        run_sql(con, f"{name}.sql", values)

    labels, dashboard, reports = BUCKET / "labels", BUCKET / "dashboard", BUCKET / "reports"
    for folder in (labels, dashboard, reports):
        folder.mkdir(parents=True, exist_ok=True)
    con.table("gbm_account_labels").write_parquet(str(labels / "labels.parquet"))
    run_step("build_graph_features.py", rule_features=RULE_FEATURES, out=BUCKET / "graph")
    run_step("train.py", features=RULE_FEATURES / "features", labels=labels, out=BUCKET / "scores")
    run_step("evaluate.py", scores=BUCKET / "scores" / "account_scores.csv", motifs=BUCKET / "graph" / "motifs", out=dashboard)

    run_sql(con, "reports/q2_corridors.sql", values).df().to_csv(dashboard / "q2_corridors.csv", index=False)
    for name in REPORTS:
        report = run_sql(con, f"reports/{name}.sql", values).df()
        report.to_csv(reports / f"{name}.csv", index=False)
        print(f"=== {name}\n{report.head(10).to_string(index=False)}")


if __name__ == "__main__":
    main()
