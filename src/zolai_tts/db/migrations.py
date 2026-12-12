"""Additive schema evolution for the studio database.

``SQLModel.metadata.create_all`` is create-only: it never touches a table that
already exists. That is fine while a model only gains tables, but the studio has
to keep working across three kinds of change:

* a new column on an existing model  -> ``ALTER TABLE ADD COLUMN``
* a column that became nullable      -> SQLite cannot relax ``NOT NULL`` in place,
  so the table is rebuilt inside one transaction with the rows carried over
* PostgreSQL can drop the constraint directly with ``ALTER COLUMN … DROP NOT NULL``

Everything here is bounded and reversible-by-transaction: a rebuild is verified
by row count and rolls back if the copy does not restore every row. Nothing is
ever dropped without its rows being re-inserted first.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Engine, inspect, text
from sqlmodel import SQLModel

from .models import utcnow  # noqa: F401  (kept for metadata resolution parity)


def sync_schema(engine: Engine) -> dict[str, list[str]]:
    """Bring an existing database up to the current models. Additive only."""
    added = _add_missing_columns(engine)
    relaxed = _relax_nullability(engine)
    return {"added_columns": added, "relaxed_columns": relaxed}


def _add_missing_columns(engine: Engine) -> list[str]:
    """Add model columns that an existing table lacks."""
    inspector = inspect(engine)
    added: list[str] = []
    for table in SQLModel.metadata.sorted_tables:
        if not inspector.has_table(table.name):
            continue  # create_all just made it complete
        existing = {column["name"] for column in inspector.get_columns(table.name)}
        for column in table.columns:
            if column.name in existing:
                continue
            with engine.begin() as conn:
                conn.exec_driver_sql(_add_column_sql(engine.dialect, table.name, column))
            added.append(f"{table.name}.{column.name}")
    return added


def _relax_nullability(engine: Engine) -> list[str]:
    """Apply a model's newly-nullable column to a table that still forbids NULL."""
    inspector = inspect(engine)
    relaxed: list[str] = []
    for table in SQLModel.metadata.sorted_tables:
        if not inspector.has_table(table.name):
            continue
        actual = {column["name"]: column for column in inspector.get_columns(table.name)}
        to_relax = [
            column.name
            for column in table.columns
            if column.name in actual and not actual[column.name]["nullable"] and column.nullable
        ]
        if not to_relax:
            continue
        if engine.dialect.name == "sqlite":
            _rebuild_table(engine, table, to_relax)
        else:
            _alter_drop_not_null(engine, table.name, to_relax)
        relaxed.extend(f"{table.name}.{name}" for name in to_relax)
    return relaxed


def _rebuild_table(engine: Engine, table: Any, relaxed: list[str]) -> None:
    """Recreate one SQLite table from current model metadata, keeping every row.

    The whole thing runs in a single transaction: rows are read, the table is
    dropped and recreated from the model (so it picks up the relaxed schema),
    then the rows are written back. If the count does not match, the transaction
    is aborted and the original table is untouched.
    """
    quoted = engine.dialect.identifier_preparer.quote(table.name)
    names = [column.name for column in table.columns]
    placeholders = ", ".join(f":{name}" for name in names)
    insert_sql = f"INSERT INTO {quoted} ({', '.join(names)}) VALUES ({placeholders})"

    with engine.begin() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
        # pysqlite runs in autocommit mode here (engine.py sets
        # isolation_level=None), so engine.begin() alone does not open a
        # database transaction before DDL. Start one explicitly so the
        # DROP/CREATE pair rolls back together if the row-count guard fails.
        dbapi_connection = conn.connection.driver_connection
        if dbapi_connection is not None and not dbapi_connection.in_transaction:
            conn.exec_driver_sql("BEGIN")
        cursor = conn.exec_driver_sql(f"SELECT {', '.join(names)} FROM {quoted}")
        columns = [str(d[0]) for d in cursor.cursor.description]
        rows = [dict(zip(columns, values, strict=True)) for values in cursor.fetchall()]
        expected = len(rows)
        conn.exec_driver_sql(f"DROP TABLE {quoted}")
        table.create(bind=conn)
        if rows:
            conn.execute(text(insert_sql), rows)
        remaining = conn.exec_driver_sql(f"SELECT COUNT(*) FROM {quoted}").scalar_one()
        if int(remaining) != expected:
            raise RuntimeError(
                f"schema sync aborted: {table.name} rebuilt with {remaining} rows, "
                f"expected {expected}"
            )
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")


def _alter_drop_not_null(engine: Engine, table_name: str, relaxed: list[str]) -> None:
    quote = engine.dialect.identifier_preparer.quote
    with engine.begin() as conn:
        for name in relaxed:
            conn.exec_driver_sql(
                f"ALTER TABLE {quote(table_name)} ALTER COLUMN {quote(name)} DROP NOT NULL"
            )


def _add_column_sql(dialect: Any, table_name: str, column: Any) -> str:
    quote = dialect.identifier_preparer.quote
    sql_type = column.type.compile(dialect=dialect)
    statement = f"ALTER TABLE {quote(table_name)} ADD COLUMN {quote(column.name)} {sql_type}"
    scalar_default = (
        column.default.arg
        if column.default is not None and column.default.is_scalar
        else _server_default(column)
    )
    if not column.nullable:
        statement += f" NOT NULL DEFAULT {_literal(scalar_default, column.nullable)}"
    elif scalar_default is not None:
        statement += f" DEFAULT {_literal(scalar_default, True)}"
    return statement


def _server_default(column: Any) -> Any:
    default = column.server_default
    if default is None:
        return None
    arg = getattr(default, "arg", None)
    return getattr(arg, "text", arg)


def _literal(value: Any, nullable: bool) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    # No usable scalar: backfill history rows with a marker instead of failing.
    return "NULL" if nullable else "'unknown'"
