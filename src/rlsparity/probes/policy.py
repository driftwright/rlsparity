"""Ask PostgreSQL whether rows are visible under the enforced role."""

from psycopg import sql

from rlsparity.roles import ENFORCED_ROLE, as_role


def row_visible(model, pk, principal, *, connection, context=None):
    """Return whether the row with ``pk`` is visible to ``principal`` under RLS.

    The query runs as :data:`rlsparity.roles.ENFORCED_ROLE`; ``context`` is
    applied exactly as :func:`rlsparity.roles.as_role` does. A hidden row (or a
    pk that does not exist) yields ``False`` rather than an error.
    """
    meta = model._meta
    query = sql.SQL("SELECT 1 FROM {} WHERE {} = %s").format(
        sql.Identifier(meta.db_table), sql.Identifier(meta.pk.column)
    )
    with (
        as_role(connection, ENFORCED_ROLE, context=context, user=principal.user),
        connection.cursor() as cursor,
    ):
        cursor.execute(query, [pk])
        return cursor.fetchone() is not None


def visible_ids(model, principal, *, connection, context=None):
    """Return the primary-key values visible to ``principal`` under RLS."""
    meta = model._meta
    query = sql.SQL("SELECT {} FROM {}").format(
        sql.Identifier(meta.pk.column), sql.Identifier(meta.db_table)
    )
    with (
        as_role(connection, ENFORCED_ROLE, context=context, user=principal.user),
        connection.cursor() as cursor,
    ):
        cursor.execute(query)
        return [row[0] for row in cursor.fetchall()]
