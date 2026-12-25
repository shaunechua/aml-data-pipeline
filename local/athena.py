"""Runs the files in sql/ in DuckDB, translated from Athena's dialect."""
import re
from pathlib import Path

import duckdb
import sqlglot

ROOT = Path(__file__).parent.parent


def settings(dataset: str) -> dict[str, str]:
    """The values from infra/settings.example.sh for HI-Medium or HI-Small."""
    text = (ROOT / "infra" / "settings.example.sh").read_text(encoding="utf-8")
    hi_medium, hi_small = text.split("\nelse\n")
    names = hi_medium if dataset == "HI-Medium" else hi_medium + hi_small
    values = dict(re.findall(r"^\s*export (AML_\w+)=(\S+)", names, flags=re.MULTILINE))
    return values | {"AML_DATASET": dataset}


def run_sql(con: duckdb.DuckDBPyConnection, name: str, values: dict[str, str]) -> duckdb.DuckDBPyConnection:
    """Runs one file. The caller supplies the tables that Athena would read from S3."""
    text = (ROOT / "sql" / name).read_text(encoding="utf-8")
    text = re.sub(r"\$\{(AML_\w+)\}", lambda m: values[m[1]], text)
    statements = [s.strip() for s in re.sub(r"--.*", "", text).split(";") if s.strip()]
    external = {m[1] for s in statements if (m := re.match(r"CREATE EXTERNAL TABLE (\w+)", s))}
    for statement in statements:
        if statement.startswith(("CREATE EXTERNAL", "MSCK")) or statement.split()[-1] in external:
            continue
        query = re.sub(r"WITH \(format = .*?\) AS", "AS", statement, flags=re.DOTALL)
        con.execute(sqlglot.transpile(query, read="athena", write="duckdb")[0])
    return con
