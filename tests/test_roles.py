import uuid
from types import SimpleNamespace

import pytest
from django.db import connection
from psycopg import sql

from rlsparity import BYPASS_ROLE, ENFORCED_ROLE, as_role, ensure_roles


@pytest.fixture
def roles(db):
    # The db fixture opens the per-test transaction before this body runs, so
    # CREATE ROLE and its grants are rolled back with the test.
    ensure_roles(connection)
    return ENFORCED_ROLE, BYPASS_ROLE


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
