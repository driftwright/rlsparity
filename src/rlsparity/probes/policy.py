"""Ask PostgreSQL whether rows are visible or writable under the enforced role."""

from collections.abc import Callable
from typing import Any

from django.db import ProgrammingError, transaction
from psycopg import errors, sql

from rlsparity.identifiers import single_pk_column, table_parts
from rlsparity.roles import ENFORCED_ROLE, as_role


def row_visible(
    model: Any,
    pk: Any,
    principal: Any,
    *,
    connection: Any,
    context: Callable[[Any, Any], Any] | None = None,
) -> bool:
    """Return whether the row with ``pk`` is visible to ``principal`` under RLS.

    The query runs as :data:`rlsparity.roles.ENFORCED_ROLE`; ``context`` is
    applied exactly as :func:`rlsparity.roles.as_role` does. A hidden row (or a
    pk that does not exist) yields ``False`` rather than an error.
    """
    meta = model._meta
    query = sql.SQL("SELECT 1 FROM {} WHERE {} = %s").format(
        sql.Identifier(*table_parts(meta.db_table)), sql.Identifier(single_pk_column(meta))
    )
    with (
        as_role(connection, ENFORCED_ROLE, context=context, user=principal.user),
        connection.cursor() as cursor,
    ):
        cursor.execute(query, [pk])
        return cursor.fetchone() is not None


def visible_ids(
    model: Any,
    principal: Any,
    *,
    connection: Any,
    context: Callable[[Any, Any], Any] | None = None,
) -> list[Any]:
    """Return the primary-key values visible to ``principal`` under RLS."""
    meta = model._meta
    query = sql.SQL("SELECT {} FROM {}").format(
        sql.Identifier(single_pk_column(meta)), sql.Identifier(*table_parts(meta.db_table))
    )
    with (
        as_role(connection, ENFORCED_ROLE, context=context, user=principal.user),
        connection.cursor() as cursor,
    ):
        cursor.execute(query)
        return [row[0] for row in cursor.fetchall()]


def write_allowed(
    model: Any,
    operation: str,
    pk: Any,
    values: Any,
    principal: Any,
    *,
    connection: Any,
    context: Callable[[Any, Any], Any] | None = None,
) -> bool:
    """Return whether one write is allowed for ``principal`` under RLS.

    ``operation`` is ``"insert"``, ``"update"`` or ``"delete"``. ``values`` maps
    database column names to the values the write sets and is required for
    insert and update. For update and delete ``pk`` selects the row. The
    statement runs as :data:`rlsparity.roles.ENFORCED_ROLE` with ``context``
    applied, inside a savepoint that is always rolled back.

    An insert is allowed when it raises no error. An update or delete is
    allowed when exactly one row is affected. A psycopg
    ``InsufficientPrivilege`` whose message names a row-level security policy
    means the policy rejects the write. Other database errors are re-raised.
    """
    if operation not in ("insert", "update", "delete"):
        raise ValueError(f"unsupported operation: {operation!r}")
    if operation in ("insert", "update") and not values:
        raise ValueError(f"{operation} requires values")
    if operation in ("update", "delete") and pk is None:
        raise ValueError(f"{operation} requires a pk")

    query, params = _write_statement(model, operation, pk, values)
    failure = None
    allowed = False
    with as_role(connection, ENFORCED_ROLE, context=context, user=principal.user):
        try:
            with transaction.atomic(using=connection.alias):
                try:
                    with connection.cursor() as cursor:
                        cursor.execute(query, params)
                        allowed = operation == "insert" or cursor.rowcount == 1
                except ProgrammingError as error:
                    if not _is_rls_violation(error):
                        raise
                    allowed = False
                transaction.set_rollback(True, using=connection.alias)
        except Exception as error:  # noqa: BLE001 - reset the role before re-raising
            failure = error

    if failure is not None:
        raise failure
    return allowed


def _write_statement(model: Any, operation: str, pk: Any, values: Any) -> tuple[Any, list[Any]]:
    meta = model._meta
    table = sql.Identifier(*table_parts(meta.db_table))
    pk_column = single_pk_column(meta)
    values = values or {}
    columns = list(values)

    if operation == "insert":
        query = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
            table,
            sql.SQL(", ").join(sql.Identifier(column) for column in columns),
            sql.SQL(", ").join(sql.Placeholder() for _ in columns),
        )
        return query, [values[column] for column in columns]

    if operation == "update":
        assignments = sql.SQL(", ").join(
            sql.SQL("{} = %s").format(sql.Identifier(column)) for column in columns
        )
        query = sql.SQL("UPDATE {} SET {} WHERE {} = %s").format(
            table, assignments, sql.Identifier(pk_column)
        )
        return query, [values[column] for column in columns] + [pk]

    query = sql.SQL("DELETE FROM {} WHERE {} = %s").format(table, sql.Identifier(pk_column))
    return query, [pk]


def _is_rls_violation(error: Exception) -> bool:
    """Return whether ``error`` is a row-level security policy violation."""
    cause = error.__cause__ if error.__cause__ is not None else error
    return isinstance(cause, errors.InsufficientPrivilege) and "row-level security policy" in str(
        cause
    )
