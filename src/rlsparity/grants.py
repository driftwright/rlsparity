"""Build the GRANT statements a parity run needs."""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from django.contrib.auth import get_user_model
from psycopg import sql

from rlsparity.identifiers import quoted_table, single_pk_column, table_parts
from rlsparity.preconditions import MissingGrants
from rlsparity.roles import BYPASS_ROLE, ENFORCED_ROLE, ensure_roles

_KIND_KEYWORDS = {"schema": "SCHEMA", "sequence": "SEQUENCE"}
_KINDS = {"schema", "table", "sequence"}
_KIND_ORDER = {"schema": 0, "table": 1, "sequence": 2}
_ROLE_ORDER = {ENFORCED_ROLE: 0, BYPASS_ROLE: 1}
_OPERATIONS = {"POST": "insert", "PUT": "update", "PATCH": "update", "DELETE": "delete"}
_WRITE_PRIVILEGES = {"insert": "INSERT", "update": "UPDATE", "delete": "DELETE"}


def _grant_sql(role: str, privilege: str, kind: str, name: str) -> str:
    """Build one GRANT statement with quoted identifiers."""
    if kind not in _KINDS:
        raise ValueError(f"unsupported grant kind: {kind!r}")

    target = sql.Identifier(name) if kind == "schema" else sql.Identifier(*table_parts(name))
    keyword = _KIND_KEYWORDS.get(kind)
    if keyword is None:
        statement = sql.SQL("GRANT {} ON {} TO {}").format(
            sql.SQL(privilege), target, sql.Identifier(role)
        )
    else:
        statement = sql.SQL("GRANT {} ON {} {} TO {}").format(
            sql.SQL(privilege), sql.SQL(keyword), target, sql.Identifier(role)
        )
    return statement.as_string(None)


@dataclass(frozen=True)
class Grant:
    """A missing grant for one role on a schema, table or sequence.

    ``kind`` is ``"schema"``, ``"table"`` or ``"sequence"``. Table and
    sequence names may be schema-qualified.
    """

    role: str
    privilege: str
    kind: str
    name: str

    @property
    def sql(self) -> str:
        """Return the GRANT statement with quoted identifiers."""
        return _grant_sql(self.role, self.privilege, self.kind, self.name)


def order_grants(grants: Iterable[Grant]) -> list[Grant]:
    """Deduplicate grants and sort them into the report order."""
    return sorted(set(grants), key=_grant_order)


def missing_grants(
    connection: Any, cases: Iterable[Any], extra_tables: Iterable[str] = ()
) -> list[Grant]:
    """Return the grants the parity roles still need, one per statement.

    ``connection`` is the superuser connection ``ensure_roles`` needs, inside an
    open transaction. ``cases`` is a mix of ``Case``, ``ListCase`` and
    ``WriteCase``. ``extra_tables`` names more tables the bypass role must read.
    Nothing is executed. Results are deduplicated and ordered.
    """
    ensure_roles(connection)
    required = _required_grants(connection, list(cases), extra_tables)
    missing = [grant for grant in required if not _grant_present(connection, grant)]
    return order_grants(missing)


def check_grants(connection: Any, cases: Iterable[Any], extra_tables: Iterable[str] = ()) -> None:
    """Raise ``MissingGrants`` with every missing statement, one per line."""
    grants = missing_grants(connection, cases, extra_tables=extra_tables)
    if grants:
        raise MissingGrants(grants)


def _required_grants(
    connection: Any, cases: Iterable[Any], extra_tables: Iterable[str]
) -> set[Grant]:
    required: set[Grant] = set()

    def add(privilege: str, kind: str, name: str, only: str | None = None) -> None:
        for role in (only,) if only else (ENFORCED_ROLE, BYPASS_ROLE):
            required.add(Grant(role, privilege, kind, name))

    def add_schema(table: str, only: str | None = None) -> None:
        add("USAGE", "schema", _table_schema(connection, table), only=only)

    needs_user = False
    for case in cases:
        needs_user = needs_user or not _is_anonymous(case.principal)
        table = case.model._meta.db_table
        add_schema(table)
        privileges = ["SELECT"]
        if hasattr(case, "operation"):
            operation = _operation(case)
            privileges.append(_WRITE_PRIVILEGES[operation])
            if operation == "insert":
                sequence = _serial_sequence(connection, table, single_pk_column(case.model._meta))
                if sequence is not None:
                    add("USAGE", "sequence", sequence)
        for privilege in privileges:
            add(privilege, "table", table)

    if needs_user:
        table = get_user_model()._meta.db_table
        add_schema(table, only=BYPASS_ROLE)
        add("SELECT", "table", table, only=BYPASS_ROLE)
    for table in extra_tables:
        add_schema(table, only=BYPASS_ROLE)
        add("SELECT", "table", table, only=BYPASS_ROLE)
    return required


def _grant_present(connection: Any, grant: Grant) -> bool:
    if grant.kind == "schema":
        query, params = "has_schema_privilege(%s, %s, 'USAGE')", [grant.role, grant.name]
    elif grant.kind == "sequence":
        query = "has_sequence_privilege(%s, %s, 'USAGE')"
        params = [grant.role, quoted_table(grant.name)]
    else:
        query = "has_table_privilege(%s, %s, %s)"
        params = [grant.role, quoted_table(grant.name), grant.privilege]
    with connection.cursor() as cursor:
        cursor.execute("SELECT " + query, params)
        return cursor.fetchone()[0] is True


def _grant_order(grant: Grant) -> tuple[int, str, int, str]:
    return (_KIND_ORDER[grant.kind], grant.name, _ROLE_ORDER[grant.role], grant.privilege)


def _table_schema(connection: Any, table: str) -> str:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT n.nspname FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE c.oid = to_regclass(%s)",
            [quoted_table(table)],
        )
        row = cursor.fetchone()
    if row is not None:
        return row[0]
    parts = table_parts(table)
    return parts[0] if len(parts) > 1 else "public"


def _serial_sequence(connection: Any, table: str, pk_column: str) -> str | None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_get_serial_sequence(%s, %s)", [quoted_table(table), pk_column])
        return cursor.fetchone()[0]


def _is_anonymous(principal: Any) -> bool:
    user = getattr(principal, "user", None)
    return user is None or getattr(user, "is_anonymous", False) is True


def _method(case: Any) -> str:
    method = getattr(case, "method", "GET") or "GET"
    return method.upper() if isinstance(method, str) else "GET"


def _operation(case: Any) -> str:
    operation = getattr(case, "operation", None) or _OPERATIONS.get(_method(case))
    if operation not in _WRITE_PRIVILEGES:
        raise ValueError(f"unsupported write operation {operation!r} for method {_method(case)!r}")
    return operation
