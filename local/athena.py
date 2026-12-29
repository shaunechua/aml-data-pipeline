"""Runs the files in sql/ in DuckDB, translated from Athena's dialect."""
from pathlib import Path

import duckdb
import sqlglot
from sqlglot import exp

from infra.config import load_settings, render_template

ROOT = Path(__file__).parent.parent


def settings(dataset: str) -> dict[str, str]:
    """Return merged settings from infra/settings.example.env and infra/datasets.json."""
    return load_settings(dataset=dataset)


def _is_external_create(stmt: exp.Expr) -> bool:
    if not isinstance(stmt, exp.Create):
        return False
    props = stmt.args.get("properties")
    return isinstance(props, exp.Properties) and any(isinstance(p, exp.ExternalProperty) for p in props.expressions)


def _external_table_schema(stmt: exp.Create) -> tuple[str, list[str]]:
    if not isinstance(stmt.this, exp.Schema) or not isinstance(stmt.this.this, exp.Table):
        raise TypeError(f"Expected CREATE EXTERNAL TABLE schema, got: {stmt.sql(dialect='athena')}")
    table_name = stmt.this.this.name
    columns = [c.name for c in stmt.this.expressions if isinstance(c, exp.ColumnDef)]
    props = stmt.args.get("properties")
    if isinstance(props, exp.Properties):
        for prop in props.expressions:
            if isinstance(prop, exp.PartitionedByProperty) and isinstance(prop.this, exp.Schema):
                columns.extend(c.name for c in prop.this.expressions if isinstance(c, exp.ColumnDef))
    return table_name, columns


def _dropped_table_names(stmt: exp.Drop) -> list[str]:
    return [table.name.lower() for table in stmt.find_all(exp.Table)]


def _verify_external_table(con: duckdb.DuckDBPyConnection, table_name: str, expected_cols: list[str]) -> None:
    try:
        actual_cols = [row[0] for row in con.execute(f"DESCRIBE {table_name}").fetchall()]
    except duckdb.CatalogException as exc:
        raise ValueError(f"External table '{table_name}' must be loaded before running its DDL") from exc
    if [c.lower() for c in actual_cols] != [c.lower() for c in expected_cols]:
        raise ValueError(
            f"External table '{table_name}' columns {actual_cols} do not match Athena DDL {expected_cols}"
        )


def parse_athena_sql(name: str, values: dict[str, str]) -> list[exp.Expr]:
    text = render_template((ROOT / "sql" / name).read_text(encoding="utf-8"), values)
    return [stmt for stmt in sqlglot.parse(text, read="athena") if stmt is not None]


def run_sql(con: duckdb.DuckDBPyConnection, name: str, values: dict[str, str]) -> duckdb.DuckDBPyConnection:
    """Runs one SQL file in DuckDB and validates external table schemas against Athena DDL."""
    statements = parse_athena_sql(name, values)
    external_schemas = {
        table_name.lower(): cols
        for stmt in statements
        if _is_external_create(stmt) and isinstance(stmt, exp.Create)
        for table_name, cols in [_external_table_schema(stmt)]
    }
    for stmt in statements:
        if isinstance(stmt, exp.Command) and stmt.sql(dialect="athena").upper().startswith("MSCK REPAIR TABLE"):
            continue
        if isinstance(stmt, exp.Drop):
            dropped = _dropped_table_names(stmt)
            if dropped and set(dropped) <= set(external_schemas):
                continue
        if _is_external_create(stmt) and isinstance(stmt, exp.Create):
            table_name, expected_cols = _external_table_schema(stmt)
            _verify_external_table(con, table_name, expected_cols)
            continue
        # Strip Athena CTAS storage properties (format, external_location) via AST before transpiling.
        if isinstance(stmt, exp.Create) and stmt.args.get("kind") == "TABLE" and stmt.expression is not None:
            stmt = stmt.copy()
            stmt.set("properties", None)
        con.execute(stmt.sql(dialect="duckdb"))
    return con
