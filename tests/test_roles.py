import re
import uuid
from types import SimpleNamespace

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from psycopg import sql

from rlsparity import BYPASS_ROLE, ENFORCED_ROLE, as_role, ensure_roles

ROLE_LOOKUP = re.compile(r"\bFROM\s+pg_roles\s+WHERE\b", re.IGNORECASE)


@pytest.fixture
def roles(db):
    # The db fixture opens the per-test transaction before this body runs, so
    # CREATE ROLE and its grants are rolled back with the test.
    ensure_roles(connection)
    return ENFORCED_ROLE, BYPASS_ROLE


def _flatten_params(params):
    for value in params:
        if isinstance(value, (list, tuple, set)):
            yield from _flatten_params(value)
        else:
            yield value


def _is_role_lookup(statement, params):
    if not isinstance(statement, str) or not ROLE_LOOKUP.search(statement) or params is None:
        return False
    return any(value in (ENFORCED_ROLE, BYPASS_ROLE) for value in _flatten_params(params))


class _StaleRoleCatalogCursor:
    """Hide existing roles, as if another session committed just after the read."""

    def __init__(self, cursor):
        self._cursor = cursor

    def execute(self, statement, params=None):
        if _is_role_lookup(statement, params):
            statement = ROLE_LOOKUP.sub("FROM pg_roles WHERE false AND", statement, count=1)
        self._cursor.execute(statement, params)

    def __enter__(self):
        self._cursor.__enter__()
        return self

    def __exit__(self, *exc_info):
        return self._cursor.__exit__(*exc_info)

    def __getattr__(self, name):
        return getattr(self._cursor, name)


class _StaleRoleCatalogConnection:
    def __init__(self, connection):
        self._connection = connection

    def cursor(self):
        return _StaleRoleCatalogCursor(self._connection.cursor())

    def __getattr__(self, name):
        return getattr(self._connection, name)


def test_ensure_roles_creates_roles_with_expected_attributes(roles):
    assert ENFORCED_ROLE == "rlsparity_enforced"
    assert BYPASS_ROLE == "rlsparity_bypass"

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT rolname, rolsuper, rolbypassrls, rolcanlogin "
            "FROM pg_roles WHERE rolname IN (%s, %s)",
            [ENFORCED_ROLE, BYPASS_ROLE],
        )
        attributes = {row[0]: row[1:] for row in cursor.fetchall()}

    assert attributes[ENFORCED_ROLE] == (False, False, False)
    assert attributes[BYPASS_ROLE] == (False, True, False)

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT count(*) FROM pg_class c JOIN pg_roles r ON r.oid = c.relowner "
            "WHERE r.rolname = %s",
            [ENFORCED_ROLE],
        )
        assert cursor.fetchone()[0] == 0


def test_ensure_roles_is_idempotent(roles):
    ensure_roles(connection)
    ensure_roles(connection)


def test_ensure_roles_second_call_issues_no_write_statements(roles):
    with CaptureQueriesContext(connection) as queries:
        ensure_roles(connection)

    writes = [
        query["sql"]
        for query in queries.captured_queries
        if re.match(r"\s*(CREATE|ALTER|GRANT)\b", query["sql"], re.IGNORECASE)
    ]
    assert writes == []


def test_ensure_roles_survives_concurrent_creation(roles):
    # The catalog read runs before another session's CREATE ROLE commits, so
    # the roles look missing while the CREATE has to tolerate duplicate_object.
    ensure_roles(_StaleRoleCatalogConnection(connection))

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT rolname, rolsuper, rolbypassrls, rolcanlogin "
            "FROM pg_roles WHERE rolname IN (%s, %s)",
            [ENFORCED_ROLE, BYPASS_ROLE],
        )
        attributes = {row[0]: tuple(row[1:]) for row in cursor.fetchall()}

    assert attributes[ENFORCED_ROLE] == (False, False, False)
    assert attributes[BYPASS_ROLE] == (False, True, False)


def test_ensure_roles_converges_wrong_attributes(roles):
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL("ALTER ROLE {} LOGIN NOSUPERUSER BYPASSRLS").format(
                sql.Identifier(ENFORCED_ROLE)
            )
        )
        cursor.execute(
            sql.SQL("ALTER ROLE {} NOLOGIN NOBYPASSRLS").format(sql.Identifier(BYPASS_ROLE))
        )

    ensure_roles(connection)

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT rolname, rolsuper, rolbypassrls, rolcanlogin "
            "FROM pg_roles WHERE rolname IN (%s, %s)",
            [ENFORCED_ROLE, BYPASS_ROLE],
        )
        attributes = {row[0]: tuple(row[1:]) for row in cursor.fetchall()}

    assert attributes[ENFORCED_ROLE] == (False, False, False)
    assert attributes[BYPASS_ROLE] == (False, True, False)


def test_as_role_switches_current_user(roles):
    with connection.cursor() as cursor:
        cursor.execute("SELECT session_user")
        session_user = cursor.fetchone()[0]

    with as_role(connection, ENFORCED_ROLE):
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_user, session_user")
            current_user, session_user_inside = cursor.fetchone()

        assert current_user == ENFORCED_ROLE
        assert session_user_inside == session_user


def test_as_role_runs_context_and_sets_guc(roles):
    user = SimpleNamespace(pk=7)
    calls = []

    def context(cursor, context_user):
        calls.append((cursor, context_user))
        cursor.execute("SELECT set_config('app.user_id', %s, true)", [str(context_user.pk)])

    with as_role(connection, ENFORCED_ROLE, context=context, user=user) as conn:
        assert conn is connection
        with conn.cursor() as cursor:
            cursor.execute("SELECT current_setting('app.user_id', true)")
            assert cursor.fetchone()[0] == "7"

    assert len(calls) == 1
    assert hasattr(calls[0][0], "execute")
    assert calls[0][1] is user


def test_as_role_exit_contract(roles):
    user = SimpleNamespace(pk=7)

    def context(cursor, context_user):
        cursor.execute("SELECT set_config('app.user_id', %s, true)", [str(context_user.pk)])

    with connection.cursor() as cursor:
        cursor.execute("SELECT current_user")
        user_before = cursor.fetchone()[0]

    with as_role(connection, ENFORCED_ROLE, context=context, user=user):
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_user, current_setting('app.user_id', true)")
            current_user, guc_inside = cursor.fetchone()

        assert current_user == ENFORCED_ROLE
        assert guc_inside == "7"

    with connection.cursor() as cursor:
        cursor.execute("SELECT current_user, current_setting('app.user_id', true)")
        current_user, guc_after = cursor.fetchone()

    assert current_user == user_before
    # The context setting is transaction-scoped, not block-scoped.
    assert guc_after == "7"


@pytest.mark.django_db(transaction=True)
def test_as_role_requires_open_transaction():
    # transaction=True runs this body in autocommit, outside any atomic block.
    assert connection.in_atomic_block is False
    assert connection.get_autocommit() is True

    with connection.cursor() as cursor:
        cursor.execute("SELECT session_user")
        session_user = cursor.fetchone()[0]

    with pytest.raises(RuntimeError, match="open transaction"), as_role(connection, ENFORCED_ROLE):
        pass

    with connection.cursor() as cursor:
        cursor.execute("SELECT current_user")
        assert cursor.fetchone()[0] == session_user


def test_as_role_issues_only_set_and_reset(roles):
    statements = []

    def collect(execute, statement, params, many, context):
        statements.append(statement if isinstance(statement, str) else statement.as_string(None))
        return execute(statement, params, many, context)

    with connection.execute_wrapper(collect), as_role(connection, ENFORCED_ROLE):
        pass

    assert not any(
        re.search(r"SELECT\s+current_user", statement, re.IGNORECASE) for statement in statements
    ), statements
    assert len(statements) == 2, statements
    assert re.match(r"SET LOCAL ROLE", statements[0], re.IGNORECASE), statements
    assert statements[1].upper() == "RESET ROLE", statements


def test_ensure_roles_requires_superuser(db):
    temp_role = f"rlsparity_nosuper_{uuid.uuid4().hex[:12]}"
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL("CREATE ROLE {} NOLOGIN NOSUPERUSER").format(sql.Identifier(temp_role))
        )

    try:
        with connection.cursor() as cursor:
            cursor.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(temp_role)))

        with pytest.raises(RuntimeError, match="superuser"):
            ensure_roles(connection)
    finally:
        with connection.cursor() as cursor:
            cursor.execute("RESET ROLE")
