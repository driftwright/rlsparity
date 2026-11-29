"""The checks work when the test connection is not a superuser."""

from types import SimpleNamespace

import pytest
from django.db import connection
from psycopg import sql

from rlsparity import (
    BYPASS_ROLE,
    ENFORCED_ROLE,
    Principal,
    RLSNotActive,
    check_preconditions,
    ensure_roles,
)
from rlsparity.probes import row_visible, visible_ids

TABLE = "rlsparity_nonsuperuser_note"
POLICY = "rlsparity_nonsuperuser_note_owner"
APP_ROLE = "rlsparity_nonsuperuser_app"
OWNER_ROLE = "rlsparity_nonsuperuser_owner"


class NoteModel:
    class _meta:
        db_table = TABLE
        pk = SimpleNamespace(column="id", to_python=int)


def set_user_id(cursor, user):
    cursor.execute(
        "SELECT set_config('app.user_id', %s, true)", ["" if user is None else str(user.pk)]
    )


@pytest.fixture
def notes(db):
    ensure_roles(connection)
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL(
                "CREATE TABLE {t} (id integer PRIMARY KEY, owner_id integer NOT NULL);"
                "ALTER TABLE {t} ENABLE ROW LEVEL SECURITY;"
                "CREATE POLICY {p} ON {t} FOR SELECT "
                "USING (current_setting('app.user_id', true) = owner_id::text);"
                "GRANT USAGE ON SCHEMA public TO {enforced}, {bypass};"
                "GRANT SELECT ON {t} TO {enforced}, {bypass};"
                "INSERT INTO {t} (id, owner_id) VALUES (1, 7)"
            ).format(
                t=sql.Identifier(TABLE),
                p=sql.Identifier(POLICY),
                enforced=sql.Identifier(ENFORCED_ROLE),
                bypass=sql.Identifier(BYPASS_ROLE),
            )
        )

    return Principal(SimpleNamespace(pk=7), label="owner")


def test_checks_run_after_switch_to_a_non_superuser_app_role(notes):
    with connection.cursor() as cursor:
        cursor.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(sql.Identifier(APP_ROLE)))
        cursor.execute(
            sql.SQL("GRANT {}, {} TO {}").format(
                sql.Identifier(ENFORCED_ROLE),
                sql.Identifier(BYPASS_ROLE),
                sql.Identifier(APP_ROLE),
            )
        )
        cursor.execute(
            sql.SQL("SET LOCAL SESSION AUTHORIZATION {}").format(sql.Identifier(APP_ROLE))
        )
        cursor.execute("SELECT current_user, rolsuper FROM pg_roles WHERE rolname = current_user")
        assert cursor.fetchone() == (APP_ROLE, False)

    assert (
        check_preconditions(connection, NoteModel, 1, context=set_user_id, user=notes.user) is None
    )
    assert row_visible(NoteModel, 1, notes, connection=connection, context=set_user_id) is True
    assert visible_ids(NoteModel, notes, connection=connection, context=set_user_id) == [1]

    with pytest.raises(RuntimeError, match="requires a superuser connection"):
        ensure_roles(connection)


def test_owner_membership_makes_rls_inactive(notes):
    with connection.cursor() as cursor:
        cursor.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(sql.Identifier(OWNER_ROLE)))
        cursor.execute(
            sql.SQL("ALTER TABLE {} OWNER TO {}").format(
                sql.Identifier(TABLE), sql.Identifier(OWNER_ROLE)
            )
        )
        cursor.execute(
            sql.SQL("GRANT {} TO {}").format(
                sql.Identifier(OWNER_ROLE), sql.Identifier(ENFORCED_ROLE)
            )
        )

    with pytest.raises(RLSNotActive) as info:
        check_preconditions(connection, NoteModel, 1, context=set_user_id, user=notes.user)

    assert "member of the table owner" in str(info.value)
