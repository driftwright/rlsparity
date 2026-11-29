from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from psycopg import sql

from rlsparity import (
    BYPASS_ROLE,
    ENFORCED_ROLE,
    NegativeControlFailed,
    PolicyUsesDatabaseUser,
    PreconditionError,
    Principal,
    RLSNotActive,
    RoleHasBypassRLS,
    RoleMissingWriteGrant,
    RoleOwnsTable,
    check_preconditions,
    check_write_privilege,
    ensure_roles,
)
from rlsparity.identifiers import single_pk_column
from rlsparity.probes import row_visible, visible_ids, write_allowed

COMPOSITE_TABLE = "rlsparity_composite_note"


@pytest.fixture
def roles(db):
    ensure_roles(connection)


@pytest.fixture
def notes(roles):
    with connection.cursor() as cursor:
        cursor.execute("CREATE TABLE rlsparity_note (id integer PRIMARY KEY, body text)")
        cursor.execute("ALTER TABLE rlsparity_note ENABLE ROW LEVEL SECURITY")
        cursor.execute("GRANT SELECT ON rlsparity_note TO rlsparity_bypass, rlsparity_enforced")
        cursor.execute("INSERT INTO rlsparity_note (id, body) VALUES (1, 'hello')")

    return SimpleNamespace(
        _meta=SimpleNamespace(
            db_table="rlsparity_note",
            pk=SimpleNamespace(column="id"),
        )
    )


def composite_model(db_table=COMPOSITE_TABLE):
    return SimpleNamespace(
        _meta=SimpleNamespace(
            db_table=db_table,
            pk=SimpleNamespace(column=None, columns=("tenant_id", "note_id")),
        )
    )


@pytest.fixture
def composite_notes(roles):
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL(
                "CREATE TABLE {table} (tenant_id integer, note_id integer, owner_id integer);"
                "ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;"
                "CREATE POLICY allow_all ON {table} FOR SELECT USING (true);"
                "GRANT SELECT, UPDATE ON {table} TO {enforced}, {bypass};"
                "INSERT INTO {table} VALUES (1, 2, 1)"
            ).format(
                table=sql.Identifier(COMPOSITE_TABLE),
                enforced=sql.Identifier(ENFORCED_ROLE),
                bypass=sql.Identifier(BYPASS_ROLE),
            )
        )
    return composite_model()


def test_happy_path_returns_none_and_forwards_context(notes):
    user = SimpleNamespace(pk=7)
    calls = []

    def context(cursor, context_user):
        calls.append(context_user)
        cursor.execute("SELECT set_config('app.user_id', %s, true)", [str(context_user.pk)])

    assert check_preconditions(connection, notes, 1, context=context, user=user) is None
    assert calls == [user]


def test_rls_disabled_raises_rls_not_active(notes):
    with connection.cursor() as cursor:
        cursor.execute("ALTER TABLE rlsparity_note DISABLE ROW LEVEL SECURITY")

    with pytest.raises(RLSNotActive, match="ENABLE ROW LEVEL SECURITY"):
        check_preconditions(connection, notes, 1)


def test_enforced_role_with_bypassrls_raises(notes):
    with connection.cursor() as cursor:
        cursor.execute(sql.SQL("ALTER ROLE {} BYPASSRLS").format(sql.Identifier(ENFORCED_ROLE)))

    with pytest.raises(RoleHasBypassRLS, match=ENFORCED_ROLE):
        check_preconditions(connection, notes, 1)


def test_enforced_role_owning_table_raises(notes):
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL("ALTER TABLE rlsparity_note OWNER TO {}").format(sql.Identifier(ENFORCED_ROLE))
        )

    with pytest.raises(RoleOwnsTable, match="owns"):
        check_preconditions(connection, notes, 1)


def test_enforced_role_owning_a_forced_table_passes(roles):
    table = "rlsparity_forced_note"
    model = SimpleNamespace(_meta=SimpleNamespace(db_table=table, pk=SimpleNamespace(column="id")))
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL(
                "CREATE TABLE {table} (id integer PRIMARY KEY, owner_id integer);"
                "ALTER TABLE {table} OWNER TO {enforced};"
                "ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;"
                "ALTER TABLE {table} FORCE ROW LEVEL SECURITY;"
                "CREATE POLICY allow_all ON {table} FOR SELECT USING (true);"
                "GRANT SELECT ON {table} TO {bypass};"
                "INSERT INTO {table} (id, owner_id) VALUES (1, 1)"
            ).format(
                table=sql.Identifier(table),
                enforced=sql.Identifier(ENFORCED_ROLE),
                bypass=sql.Identifier(BYPASS_ROLE),
            )
        )

    assert check_preconditions(connection, model, 1) is None


@pytest.mark.parametrize(
    ("kind", "table", "statement"),
    [
        ("view", "rlsparity_note_view", "CREATE VIEW {table} AS SELECT * FROM {base}"),
        (
            "materialized view",
            "rlsparity_note_matview",
            "CREATE MATERIALIZED VIEW {table} AS SELECT * FROM {base}",
        ),
    ],
)
def test_relation_that_is_not_a_table_raises_underlying_table_error(roles, kind, table, statement):
    base = "rlsparity_view_base"
    model = SimpleNamespace(_meta=SimpleNamespace(db_table=table, pk=SimpleNamespace(column="id")))
    with connection.cursor() as cursor:
        cursor.execute(f"CREATE TABLE {base} (id integer PRIMARY KEY, owner_id integer)")
        cursor.execute(statement.format(table=table, base=base))

    with pytest.raises(PreconditionError, match="underlying table") as info:
        check_preconditions(connection, model, 1)

    assert kind in str(info.value)
    assert "ENABLE ROW LEVEL SECURITY" not in str(info.value)


def test_rls_enabled_but_inactive_points_at_role_attributes(notes):
    with connection.cursor() as cursor:
        cursor.execute(sql.SQL("ALTER ROLE {} SUPERUSER").format(sql.Identifier(ENFORCED_ROLE)))

    with pytest.raises(RLSNotActive, match="BYPASSRLS") as info:
        check_preconditions(connection, notes, 1)

    assert "ENABLE ROW LEVEL SECURITY" not in str(info.value)


def test_missing_row_fails_the_negative_control(notes):
    with pytest.raises(NegativeControlFailed, match="999"):
        check_preconditions(connection, notes, 999)


def test_missing_grant_fails_the_negative_control(notes):
    with connection.cursor() as cursor:
        cursor.execute("REVOKE SELECT ON rlsparity_note FROM rlsparity_bypass")

    with pytest.raises(NegativeControlFailed, match="GRANT SELECT"):
        check_preconditions(connection, notes, 1)


def test_list_preconditions_without_a_pk_pass(notes):
    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM rlsparity_note")

    assert check_preconditions(connection, notes) is None


@pytest.mark.parametrize("pk", [None, 1])
def test_bypass_role_without_bypassrls_raises(notes, pk):
    with connection.cursor() as cursor:
        cursor.execute(sql.SQL("ALTER ROLE {} NOBYPASSRLS").format(sql.Identifier(BYPASS_ROLE)))

    with pytest.raises(PreconditionError, match="BYPASSRLS") as info:
        check_preconditions(connection, notes, pk)

    message = str(info.value)
    assert f"ALTER ROLE {BYPASS_ROLE} BYPASSRLS" in message
    assert "ensure_roles" in message


def test_list_preconditions_still_require_the_bypass_select_grant(notes):
    with connection.cursor() as cursor:
        cursor.execute("REVOKE SELECT ON rlsparity_note FROM rlsparity_bypass")

    with pytest.raises(NegativeControlFailed, match="GRANT SELECT"):
        check_preconditions(connection, notes)


def test_list_preconditions_still_check_rls(notes):
    with connection.cursor() as cursor:
        cursor.execute("ALTER TABLE rlsparity_note DISABLE ROW LEVEL SECURITY")

    with pytest.raises(RLSNotActive, match="ENABLE ROW LEVEL SECURITY"):
        check_preconditions(connection, notes)


@pytest.mark.parametrize("pk", [None, 1])
def test_enforced_missing_select_raises_with_grant(roles, pk):
    table = "rlsparity_no_enforced_select"
    model = SimpleNamespace(_meta=SimpleNamespace(db_table=table, pk=SimpleNamespace(column="id")))
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL(
                "CREATE TABLE {table} (id integer PRIMARY KEY, owner_id integer);"
                "ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;"
                "CREATE POLICY allow_all ON {table} FOR SELECT USING (true);"
                "GRANT SELECT ON {table} TO {bypass};"
                "INSERT INTO {table} (id, owner_id) VALUES (1, 1)"
            ).format(table=sql.Identifier(table), bypass=sql.Identifier(BYPASS_ROLE))
        )

    with pytest.raises(PreconditionError, match="GRANT SELECT") as info:
        check_preconditions(connection, model, pk)

    assert f"GRANT SELECT ON {table} TO {ENFORCED_ROLE}" in str(info.value)


def test_real_django_model_passes(roles):
    user_model = get_user_model()
    user = user_model.objects.create(username="rlsparity-preconditions-user")

    with connection.cursor() as cursor:
        cursor.execute("ALTER TABLE auth_user ENABLE ROW LEVEL SECURITY")
        cursor.execute("GRANT SELECT ON auth_user TO rlsparity_bypass, rlsparity_enforced")

    assert check_preconditions(connection, user_model, user.pk) is None


def test_policy_using_current_user_raises(notes):
    with connection.cursor() as cursor:
        cursor.execute(
            "CREATE POLICY rlsparity_policy ON rlsparity_note FOR SELECT "
            "USING (current_user = 'someone')"
        )

    with pytest.raises(PolicyUsesDatabaseUser, match="current_user") as info:
        check_preconditions(connection, notes, 1)

    assert "rlsparity_policy" in str(info.value)
    assert "rlsparity_note" in str(info.value)


def test_policy_using_session_user_in_with_check_raises(notes):
    with connection.cursor() as cursor:
        cursor.execute(
            "CREATE POLICY rlsparity_policy ON rlsparity_note FOR ALL "
            "USING (true) WITH CHECK (session_user = 'someone')"
        )

    with pytest.raises(PolicyUsesDatabaseUser, match="session_user"):
        check_preconditions(connection, notes, 1)


def test_policy_using_session_setting_returns_none(roles):
    table = "rlsparity_session_setting"
    model = SimpleNamespace(_meta=SimpleNamespace(db_table=table, pk=SimpleNamespace(column="id")))
    with connection.cursor() as cursor:
        cursor.execute(f"CREATE TABLE {table} (id integer PRIMARY KEY, owner_id integer)")
        cursor.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        cursor.execute(
            f"CREATE POLICY {table}_policy ON {table} FOR SELECT "
            "USING (current_setting('app.user_id', true) = owner_id::text)"
        )
        cursor.execute(f"GRANT SELECT ON {table} TO rlsparity_bypass, rlsparity_enforced")
        cursor.execute(f"INSERT INTO {table} (id, owner_id) VALUES (1, 7)")

    user = SimpleNamespace(pk=7)

    def context(cursor, context_user):
        cursor.execute("SELECT set_config('app.user_id', %s, true)", [str(context_user.pk)])

    assert check_preconditions(connection, model, 1, context=context, user=user) is None


def test_policy_with_substring_identifier_does_not_raise(notes):
    with connection.cursor() as cursor:
        cursor.execute("ALTER TABLE rlsparity_note ADD COLUMN user_id integer")
        cursor.execute(
            "CREATE POLICY rlsparity_policy ON rlsparity_note FOR SELECT USING (user_id = 1)"
        )

    assert check_preconditions(connection, notes, 1) is None


def test_policy_with_user_in_a_setting_name_does_not_raise(notes):
    with connection.cursor() as cursor:
        cursor.execute(
            "CREATE POLICY rlsparity_policy ON rlsparity_note FOR SELECT "
            "USING (current_setting('app.user', true) = body)"
        )

    assert check_preconditions(connection, notes, 1) is None


def test_missing_role_raises_precondition_error(notes):
    with connection.cursor() as cursor:
        cursor.execute("REVOKE ALL ON rlsparity_note FROM rlsparity_enforced")
        cursor.execute("REVOKE rlsparity_enforced FROM CURRENT_USER")
        cursor.execute("DROP ROLE rlsparity_enforced")

    with pytest.raises(PreconditionError, match="ensure_roles"):
        check_preconditions(connection, notes, 1)


def test_exception_hierarchy_is_exported():
    assert callable(check_preconditions)
    assert issubclass(PreconditionError, RuntimeError)
    for error in (
        RoleHasBypassRLS,
        RoleOwnsTable,
        RLSNotActive,
        NegativeControlFailed,
        PolicyUsesDatabaseUser,
        RoleMissingWriteGrant,
    ):
        assert issubclass(error, PreconditionError)


def test_single_pk_column_returns_the_model_column(notes):
    assert single_pk_column(notes._meta) == "id"


def test_single_pk_column_rejects_a_composite_primary_key(composite_notes):
    with pytest.raises(PreconditionError, match="composite primary key") as info:
        single_pk_column(composite_notes._meta)

    message = str(info.value)
    assert "not supported" in message
    assert COMPOSITE_TABLE in message


@pytest.mark.parametrize("pk", [None, (1, 2)])
def test_composite_pk_fails_preconditions_with_a_clear_error(composite_notes, pk):
    with pytest.raises(PreconditionError, match="composite primary key") as info:
        check_preconditions(connection, composite_notes, pk)

    assert "not supported" in str(info.value)


@pytest.mark.parametrize(
    "probe",
    [
        lambda model: row_visible(model, (1, 2), Principal(None), connection=connection),
        lambda model: visible_ids(model, Principal(None), connection=connection),
        lambda model: write_allowed(
            model, "update", (1, 2), {"owner_id": 2}, Principal(None), connection=connection
        ),
    ],
    ids=["row_visible", "visible_ids", "write_allowed"],
)
def test_composite_pk_fails_policy_probes_with_a_clear_error(composite_notes, probe):
    with pytest.raises(PreconditionError, match="composite primary key"):
        probe(composite_notes)


def test_write_privilege_present_passes(notes):
    with connection.cursor() as cursor:
        cursor.execute("GRANT UPDATE ON rlsparity_note TO rlsparity_enforced, rlsparity_bypass")

    assert check_write_privilege(connection, notes, "update") is None


def test_missing_write_grant_names_the_bypass_role(notes):
    with connection.cursor() as cursor:
        cursor.execute("GRANT UPDATE ON rlsparity_note TO rlsparity_enforced")

    with pytest.raises(RoleMissingWriteGrant) as info:
        check_write_privilege(connection, notes, "update")

    message = str(info.value)
    assert BYPASS_ROLE in message
    assert f"GRANT UPDATE ON rlsparity_note TO {BYPASS_ROLE}" in message


def test_missing_write_grant_raises_with_grant_hint(notes):
    with pytest.raises(
        RoleMissingWriteGrant,
        match="GRANT UPDATE ON rlsparity_note TO rlsparity_enforced",
    ):
        check_write_privilege(connection, notes, "update")


def test_unknown_operation_is_rejected(notes):
    with pytest.raises(ValueError, match="select"):
        check_write_privilege(connection, notes, "select")
