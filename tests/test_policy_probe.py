from types import SimpleNamespace

import pytest
from django.db import connection
from psycopg import sql

from rlsparity import ENFORCED_ROLE, Principal, ensure_roles
from rlsparity.probes import row_visible, visible_ids
from rlsparity.probes.policy import row_visible as policy_row_visible

TABLE = "rlsparity_note"
POLICY = "rlsparity_note_owner"


class NoteModel:
    """A lightweight stand-in with only the model attributes the probe reads."""

    class _meta:
        db_table = TABLE
        pk = SimpleNamespace(column="id")


def set_user_context(cursor, user):
    user_id = "" if user is None else str(user.pk)
    cursor.execute("SELECT set_config('app.user_id', %s, true)", [user_id])


@pytest.fixture
def notes(db):
    # The db fixture opens the per-test transaction before this body runs, so
    # the roles, table, policy, grants and rows all roll back with the test.
    ensure_roles(connection)
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL("CREATE TABLE {} (id integer PRIMARY KEY, owner_id integer NOT NULL)").format(
                sql.Identifier(TABLE)
            )
        )
        cursor.execute(
            sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(sql.Identifier(TABLE))
        )
        cursor.execute(
            sql.SQL(
                "CREATE POLICY {} ON {} FOR SELECT "
                "USING (current_setting('app.user_id', true) = owner_id::text)"
            ).format(sql.Identifier(POLICY), sql.Identifier(TABLE))
        )
        cursor.execute(
            sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(ENFORCED_ROLE))
        )
        cursor.execute(
            sql.SQL("GRANT SELECT ON {} TO {}").format(
                sql.Identifier(TABLE), sql.Identifier(ENFORCED_ROLE)
            )
        )
        cursor.execute(
            sql.SQL("INSERT INTO {} (id, owner_id) VALUES (1, 10), (2, 20)").format(
                sql.Identifier(TABLE)
            )
        )
    return NoteModel


def test_probe_names_are_reexported():
    assert row_visible is policy_row_visible
    assert callable(visible_ids)


def test_row_visible_when_policy_allows(notes):
    principal = Principal(SimpleNamespace(pk=10), label="owner")

    assert row_visible(
        notes, 1, principal, connection=connection, context=set_user_context
    ) is True


def test_row_visible_false_when_policy_hides(notes):
    principal = Principal(SimpleNamespace(pk=10), label="owner")

    assert row_visible(
        notes, 2, principal, connection=connection, context=set_user_context
    ) is False


def test_visible_ids_returns_only_allowed_ids(notes):
    principal = Principal(SimpleNamespace(pk=10), label="owner")

    ids = visible_ids(notes, principal, connection=connection, context=set_user_context)

    assert set(ids) == {1}


def test_context_controls_visibility(notes):
    principal = Principal(SimpleNamespace(pk=10), label="owner")

    assert row_visible(notes, 1, principal, connection=connection) is False
    assert row_visible(
        notes, 1, principal, connection=connection, context=set_user_context
    ) is True


def test_probe_restores_session_user(notes):
    principal = Principal(SimpleNamespace(pk=10), label="owner")
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_user")
        session_user = cursor.fetchone()[0]

    row_visible(notes, 1, principal, connection=connection, context=set_user_context)
    visible_ids(notes, principal, connection=connection, context=set_user_context)

    with connection.cursor() as cursor:
        cursor.execute("SELECT current_user")
        assert cursor.fetchone()[0] == session_user
