"""Precondition checks for RLS parity comparisons."""

import re
from collections.abc import Iterable
from typing import Any, NamedTuple

from psycopg import sql

from rlsparity.identifiers import quoted_table, single_pk_column, table_hint, table_parts
from rlsparity.roles import BYPASS_ROLE, ENFORCED_ROLE, as_role


class PreconditionError(RuntimeError):
    """A precondition for an RLS parity check does not hold."""


class RoleHasBypassRLS(PreconditionError):
    """The enforced role has BYPASSRLS, so RLS is not enforced for it."""


class RoleOwnsTable(PreconditionError):
    """The enforced role owns the table, so RLS is not enforced for it."""


class RLSNotActive(PreconditionError):
    """Row-level security is not active for the enforced role on the table."""


class NegativeControlFailed(PreconditionError):
    """The bypass role cannot see the row, so visibility cannot be compared."""


class RoleMissingWriteGrant(PreconditionError):
    """The enforced role lacks the grant needed for the write under test."""


class MissingGrants(PreconditionError):
    """One or more grants are missing for the parity roles."""

    def __init__(self, grants: Iterable[Any]) -> None:
        self.grants = list(grants)
        super().__init__("\n".join(grant.sql for grant in self.grants))


class PolicyUsesDatabaseUser(PreconditionError):
    """A policy depends on the database user, which rlsparity cannot reproduce."""


_DATABASE_USER = re.compile(
    r"\b(current_user|session_user|current_role|session_role|user)\b", re.IGNORECASE
)
_QUOTED = re.compile(r"'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"")
_WRITE_PRIVILEGES = {
    "insert": "INSERT",
    "update": "UPDATE",
    "delete": "DELETE",
}
_TABLE_KINDS = frozenset({"r", "p"})
_RELATION_KINDS = {"v": "view", "m": "materialized view", "f": "foreign table"}


class _TableInfo(NamedTuple):
    owner: str
    relkind: str
    row_security: bool
    force_row_security: bool


def _unquoted(expression: str) -> str:
    """Drop string literals and quoted identifiers before looking for keywords."""
    return _QUOTED.sub("", expression)


def check_preconditions(
    connection: Any,
    model: Any,
    pk: Any = None,
    context: Any = None,
    user: Any = None,
) -> None:
    """Return None when all preconditions hold; otherwise raise PreconditionError.

    With no ``pk`` only the table-level checks run, for list cases.
    """
    if pk is None:
        single_pk_column(model._meta)
        check_table_preconditions(connection, model)
    else:
        check_table_preconditions(connection, model, bypass_select=False)
        check_row_precondition(
            connection, model, pk, context=context, user=user, bypass_select=True
        )


def check_table_preconditions(connection: Any, model: Any, *, bypass_select: bool = True) -> None:
    """Return None when the table-level preconditions hold.

    These checks depend only on the table and the parity roles, so a
    ``check_all`` run can do them once per table. ``bypass_select=False`` skips
    the bypass-role check when :func:`check_row_precondition` will run it.
    """
    table = model._meta.db_table

    _check_role_attributes(connection)
    table_info = _fetch_table_info(connection, table)
    _check_is_table(table, table_info)
    _check_role_owns_nothing(table, table_info)
    _check_policies_use_session_settings(connection, table)

    with as_role(connection, ENFORCED_ROLE):
        _check_can_select(connection, ENFORCED_ROLE, table)
        _check_row_security_active(connection, table, table_info)

    if bypass_select:
        with as_role(connection, BYPASS_ROLE):
            _check_can_select(connection, BYPASS_ROLE, table)


def check_row_precondition(
    connection: Any,
    model: Any,
    pk: Any,
    context: Any = None,
    user: Any = None,
    *,
    bypass_select: bool = False,
) -> None:
    """Raise NegativeControlFailed when the bypass role cannot see the row.

    ``bypass_select=True`` also checks the bypass role's SELECT grant in the same
    role switch, before reading the row.
    """
    table = model._meta.db_table
    pk_column = single_pk_column(model._meta)

    with as_role(connection, BYPASS_ROLE, context=context, user=user):
        if bypass_select:
            _check_can_select(connection, BYPASS_ROLE, table)
        _check_row_visible(connection, table, pk_column, pk)


def check_write_privilege(connection: Any, model: Any, operation: str) -> None:
    """Raise RoleMissingWriteGrant when a parity role lacks the write grant.

    ``operation`` is ``"insert"``, ``"update"`` or ``"delete"``. Both parity
    roles are checked in turn, so a grant to the session user cannot hide a
    missing grant to either role. An unknown operation raises ``ValueError``.
    """
    try:
        privilege = _WRITE_PRIVILEGES[operation]
    except KeyError:
        raise ValueError(f"unsupported operation: {operation!r}") from None

    table = model._meta.db_table
    for role in (ENFORCED_ROLE, BYPASS_ROLE):
        with (
            as_role(connection, role),
            connection.cursor() as cursor,
        ):
            cursor.execute(
                "SELECT has_table_privilege(to_regclass(%s), %s)",
                [quoted_table(table), privilege],
            )
            has_grant = cursor.fetchone()[0]

        if has_grant is not True:
            raise RoleMissingWriteGrant(
                f"role {role!r} lacks {privilege} on table {table!r}; "
                f"run GRANT {privilege} ON {table_hint(table)} TO {role}."
            )


def _check_role_attributes(connection: Any) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT rolname, rolbypassrls FROM pg_roles WHERE rolname IN (%s, %s)",
            [ENFORCED_ROLE, BYPASS_ROLE],
        )
        attributes = dict(cursor.fetchall())

    for role in (ENFORCED_ROLE, BYPASS_ROLE):
        if role not in attributes:
            raise PreconditionError(
                f"role {role!r} does not exist; call rlsparity.ensure_roles(connection) "
                "from a fixture before checking preconditions."
            )

    if attributes[ENFORCED_ROLE]:
        raise RoleHasBypassRLS(
            f"role {ENFORCED_ROLE!r} has BYPASSRLS, so RLS is not enforced for it; run "
            f"ALTER ROLE {ENFORCED_ROLE} NOBYPASSRLS (or call ensure_roles)."
        )

    if not attributes[BYPASS_ROLE]:
        raise PreconditionError(
            f"role {BYPASS_ROLE!r} lacks BYPASSRLS, so the negative control would run "
            f"with RLS enforced; run ALTER ROLE {BYPASS_ROLE} BYPASSRLS "
            "(or call ensure_roles)."
        )


def _fetch_table_info(connection: Any, table: str) -> _TableInfo:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_get_userbyid(c.relowner), c.relkind, c.relrowsecurity, "
            "c.relforcerowsecurity FROM pg_class c WHERE c.oid = to_regclass(%s)",
            [quoted_table(table)],
        )
        row = cursor.fetchone()

    if row is None:
        raise PreconditionError(
            f"table {table!r} does not exist on database alias {connection.alias!r}; "
            "create it before checking."
        )

    return _TableInfo(*row)


def _check_is_table(table: str, info: _TableInfo) -> None:
    if info.relkind in _TABLE_KINDS:
        return

    kind = _RELATION_KINDS.get(info.relkind, "relation")
    raise PreconditionError(
        f"model table {table!r} is a {kind}; row-level security is defined on the "
        "underlying table, so point Case.model at the table that holds the rows."
    )


def _check_role_owns_nothing(table: str, info: _TableInfo) -> None:
    if info.owner != ENFORCED_ROLE or info.force_row_security:
        return

    raise RoleOwnsTable(
        f"role {ENFORCED_ROLE!r} owns table {table!r} and FORCE ROW LEVEL SECURITY is "
        f"off, so RLS is not enforced for it; run ALTER TABLE {table_hint(table)} "
        "OWNER TO <another role>, or turn on FORCE ROW LEVEL SECURITY."
    )


def _check_policies_use_session_settings(connection: Any, table: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT p.polname, pg_get_expr(p.polqual, p.polrelid), "
            "pg_get_expr(p.polwithcheck, p.polrelid) "
            "FROM pg_policy p WHERE p.polrelid = to_regclass(%s) ORDER BY p.polname",
            [quoted_table(table)],
        )
        policies = cursor.fetchall()

    for name, qual, with_check in policies:
        for expression in (qual, with_check):
            if expression is None:
                continue
            match = _DATABASE_USER.search(_unquoted(expression))
            if match is not None:
                raise PolicyUsesDatabaseUser(
                    f"policy {name!r} on table {table!r} uses {match.group(0).lower()!r}; "
                    "rlsparity applies the principal through a session setting (context) and "
                    "cannot check policies that depend on current_user or session_user."
                )


def _check_row_security_active(connection: Any, table: str, info: _TableInfo) -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT row_security_active(to_regclass(%s))", [quoted_table(table)])
        active = cursor.fetchone()[0]

    if active is True:
        return

    if info.row_security:
        raise RLSNotActive(
            f"row_security_active({table!r}) is {active!r} for role {ENFORCED_ROLE!r} "
            "even though row-level security is enabled; check the role attributes "
            "(a superuser or BYPASSRLS role bypasses RLS), whether the role owns "
            "the table, and whether the role is a member of the table owner, "
            "without FORCE ROW LEVEL SECURITY."
        )

    raise RLSNotActive(
        f"row_security_active({table!r}) is {active!r} for role {ENFORCED_ROLE!r}; "
        f"run ALTER TABLE {table_hint(table)} ENABLE ROW LEVEL SECURITY."
    )


def _check_can_select(connection: Any, role: str, table: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT has_table_privilege(to_regclass(%s), 'SELECT')", [quoted_table(table)]
        )
        has_grant = cursor.fetchone()[0]

    if has_grant is True:
        return

    error = NegativeControlFailed if role == BYPASS_ROLE else PreconditionError
    raise error(
        f"role {role!r} lacks SELECT on table {table!r}; "
        f"run GRANT SELECT ON {table_hint(table)} TO {role}."
    )


def _check_row_visible(connection: Any, table: str, pk_column: str, pk: Any) -> None:
    query = sql.SQL("SELECT 1 FROM {} WHERE {} = %s").format(
        sql.Identifier(*table_parts(table)), sql.Identifier(pk_column)
    )
    with connection.cursor() as cursor:
        cursor.execute(query, [pk])
        row = cursor.fetchone()

    if row is None:
        raise NegativeControlFailed(
            f"row {pk!r} of {pk_column!r} in table {table!r} is not visible to role "
            f"{BYPASS_ROLE!r}; check that the row exists, the pk is correct and the role "
            "has SELECT."
        )
