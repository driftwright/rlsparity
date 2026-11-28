from types import SimpleNamespace

import pytest
from django.db import IntegrityError, ProgrammingError, connection
from psycopg import errors, sql

from rlsparity import ENFORCED_ROLE, Principal, ensure_roles, write_allowed
from rlsparity.probes import write_allowed as probes_write_allowed
from rlsparity.probes.policy import write_allowed as policy_write_allowed

TABLE = "rlsparity_write_note"
POLICY = "rlsparity_write_note_owner"
OWNER = "current_setting('app.user_id', true) = owner_id::text"
ALICE = Principal(SimpleNamespace(pk=10), label="alice")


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
    # the roles, table, policies, grants and rows all roll back with the test.
    ensure_roles(connection)
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL(
                "CREATE TABLE {} (id integer PRIMARY KEY, owner_id integer NOT NULL, "
                "title text NOT NULL)"
            ).format(sql.Identifier(TABLE))
        )
        cursor.execute(
            sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(sql.Identifier(TABLE))
        )
        for command in (
            f"CREATE POLICY {POLICY}_select ON {TABLE} FOR SELECT USING ({OWNER})",
            f"CREATE POLICY {POLICY}_insert ON {TABLE} FOR INSERT WITH CHECK ({OWNER})",
            (
                f"CREATE POLICY {POLICY}_update ON {TABLE} FOR UPDATE USING ({OWNER}) "
                f"WITH CHECK ({OWNER})"
            ),
            f"CREATE POLICY {POLICY}_delete ON {TABLE} FOR DELETE USING ({OWNER})",
        ):
            cursor.execute(command)
        cursor.execute(
            sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(ENFORCED_ROLE))
        )
        cursor.execute(
            sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON {} TO {}").format(
                sql.Identifier(TABLE), sql.Identifier(ENFORCED_ROLE)
            )
        )
        cursor.execute(
            sql.SQL(
                "INSERT INTO {} (id, owner_id, title) VALUES (1, 10, 'one'), (2, 20, 'two')"
            ).format(sql.Identifier(TABLE))
        )
    return NoteModel


def attempt(operation, pk, values):
    return write_allowed(
        NoteModel, operation, pk, values, ALICE,
        connection=connection, context=set_user_context,
    )  # fmt: skip


def test_probe_name_is_reexported():
    assert write_allowed is policy_write_allowed
    assert probes_write_allowed is policy_write_allowed


def test_insert_allowed_when_with_check_passes(notes):
    assert attempt("insert", None, {"id": 3, "owner_id": 10, "title": "new"}) is True


def test_insert_rejected_when_with_check_fails(notes):
    assert attempt("insert", None, {"id": 3, "owner_id": 20, "title": "new"}) is False


def test_update_allowed_when_policy_permits(notes):
    assert attempt("update", 1, {"title": "changed"}) is True


def test_update_rejected_when_using_hides_the_row(notes):
    assert attempt("update", 2, {"title": "changed"}) is False


def test_update_rejected_when_with_check_fails(notes):
    assert attempt("update", 1, {"owner_id": 20}) is False


def test_delete_allowed_when_policy_permits(notes):
    assert attempt("delete", 1, None) is True


def test_delete_rejected_when_using_hides_the_row(notes):
    assert attempt("delete", 2, None) is False


def test_allowed_insert_is_rolled_back(notes):
    assert attempt("insert", None, {"id": 3, "owner_id": 10, "title": "new"}) is True

    with connection.cursor() as cursor:
        cursor.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(TABLE)))
        assert cursor.fetchone()[0] == 2
        cursor.execute("SELECT current_user = session_user")
        assert cursor.fetchone()[0] is True


def test_allowed_update_and_delete_are_rolled_back(notes):
    assert attempt("update", 1, {"title": "changed"}) is True
    assert attempt("delete", 1, None) is True

    with connection.cursor() as cursor:
        cursor.execute(sql.SQL("SELECT title FROM {} WHERE id = 1").format(sql.Identifier(TABLE)))
        assert cursor.fetchone()[0] == "one"
        cursor.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(TABLE)))
        assert cursor.fetchone()[0] == 2
        cursor.execute("SELECT current_user = session_user")
        assert cursor.fetchone()[0] is True


def test_rejected_write_restores_role_and_transaction(notes):
    assert attempt("insert", None, {"id": 3, "owner_id": 20, "title": "new"}) is False

    with connection.cursor() as cursor:
        cursor.execute("SELECT current_user = session_user")
        assert cursor.fetchone()[0] is True
        cursor.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(TABLE)))
        assert cursor.fetchone()[0] == 2


def test_unrelated_error_propagates(notes):
    with pytest.raises(IntegrityError):
        attempt("insert", None, {"id": 3, "owner_id": 10})

    with connection.cursor() as cursor:
        cursor.execute("SELECT current_user = session_user")
        assert cursor.fetchone()[0] is True


def test_permission_denied_is_not_read_as_rejection(notes):
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL("REVOKE INSERT ON {} FROM {}").format(
                sql.Identifier(TABLE), sql.Identifier(ENFORCED_ROLE)
            )
        )

    with pytest.raises(ProgrammingError) as info:
        attempt("insert", None, {"id": 3, "owner_id": 10, "title": "new"})

    assert isinstance(info.value.__cause__, errors.InsufficientPrivilege)
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_user = session_user")
        assert cursor.fetchone()[0] is True


def test_insert_without_values_and_update_without_pk_raise(notes):
    with pytest.raises(ValueError, match="values"):
        attempt("insert", None, None)
    with pytest.raises(ValueError, match="pk"):
        attempt("update", None, {"title": "changed"})
