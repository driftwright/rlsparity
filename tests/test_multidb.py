from types import SimpleNamespace

import pytest
from django.db import connection, connections, transaction
from django.http import HttpResponse
from django.test import Client
from django.urls import path
from psycopg import sql

import rlsparity
from rlsparity import (
    BYPASS_ROLE,
    ENFORCED_ROLE,
    Case,
    ParityChecker,
    ParityFailure,
    PreconditionError,
    Principal,
    check_preconditions,
    ensure_roles,
)

TABLE = "rlsparity_multidb_note"
OTHER_TABLE = "rlsparity_other_note"
OTHER_POLICY = "rlsparity_other_note_policy"


class NoteModel:
    class _meta:
        db_table = TABLE
        pk = SimpleNamespace(column="id", to_python=int)


class OtherNoteModel:
    class _meta:
        db_table = OTHER_TABLE
        pk = SimpleNamespace(column="id", to_python=int)


def allow_view(request, pk):
    return HttpResponse(status=200)


def other_row_view(request, pk):
    with connections["other"].cursor() as cursor:
        cursor.execute(
            sql.SQL("SELECT id FROM {table} WHERE id = %s").format(
                table=sql.Identifier(OTHER_TABLE)
            ),
            [pk],
        )
        found = cursor.fetchone() is not None
    return HttpResponse(status=200 if found else 404)


urlpatterns = [
    path("allow/<int:pk>/", allow_view),
    path("other-row/<int:pk>/", other_row_view),
]


@pytest.fixture(autouse=True)
def view_settings(settings):
    settings.ROOT_URLCONF = __name__
    settings.MIDDLEWARE = [
        "django.contrib.sessions.middleware.SessionMiddleware",
        "django.contrib.auth.middleware.AuthenticationMiddleware",
    ]
    settings.SESSION_ENGINE = "django.contrib.sessions.backends.signed_cookies"


@pytest.fixture
def notes(db):
    ensure_roles(connection)
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL(
                "CREATE TABLE {t} (id integer PRIMARY KEY, owner_id integer NOT NULL);"
                "ALTER TABLE {t} ENABLE ROW LEVEL SECURITY;"
                "CREATE POLICY {p} ON {t} FOR SELECT USING (true);"
                "GRANT USAGE ON SCHEMA public TO {e}, {b};"
                "GRANT SELECT ON {t} TO {e}, {b};"
                "INSERT INTO {t} VALUES (1, 1)"
            ).format(
                t=sql.Identifier(TABLE),
                p=sql.Identifier("rlsparity_multidb_policy"),
                e=sql.Identifier(ENFORCED_ROLE),
                b=sql.Identifier(BYPASS_ROLE),
            )
        )


@pytest.fixture
def other_notes(db):
    other = connections["other"]
    # Roles are cluster-wide. Commit them outside the per-test transaction so
    # the default connection can see them while the table stays on "other".
    ensure_roles(other)
    with transaction.atomic(using=other.alias):
        with other.cursor() as cursor:
            cursor.execute(
                sql.SQL(
                    "CREATE TABLE {t} (id integer PRIMARY KEY, owner_id integer NOT NULL);"
                    "ALTER TABLE {t} ENABLE ROW LEVEL SECURITY;"
                    "CREATE POLICY {p} ON {t} FOR SELECT USING (true);"
                    "GRANT USAGE ON SCHEMA public TO {e}, {b};"
                    "GRANT SELECT ON {t} TO {e}, {b};"
                    "INSERT INTO {t} VALUES (1, 1)"
                ).format(
                    t=sql.Identifier(OTHER_TABLE),
                    p=sql.Identifier(OTHER_POLICY),
                    e=sql.Identifier(ENFORCED_ROLE),
                    b=sql.Identifier(BYPASS_ROLE),
                )
            )
        yield
        transaction.set_rollback(True, using=other.alias)


def test_parity_checker_is_exported():
    from rlsparity import ParityChecker as imported

    assert "ParityChecker" in rlsparity.__all__
    assert imported is ParityChecker


def test_table_error_names_the_database_alias(db):
    ensure_roles(connection)
    model = SimpleNamespace(
        _meta=SimpleNamespace(db_table="rlsparity_missing_table", pk=SimpleNamespace(column="id"))
    )

    with pytest.raises(PreconditionError) as info:
        check_preconditions(connection, model, pk=1)

    assert "database alias 'default'" in str(info.value)


def test_manual_checker_on_the_default_connection_checks_a_case(notes):
    checker = ParityChecker(Client(), connection, {})

    finding = checker.check(
        Case(principal=Principal(None, label="anon"), url="/allow/1/", model=NoteModel, pk=1)
    )

    assert finding.verdict == "OK"


@pytest.mark.django_db(databases=["default", "other"], transaction=True)
def test_other_alias_checks_the_model_on_that_alias(other_notes):
    checker = ParityChecker(Client(), connections["other"], {})
    case = Case(
        principal=Principal(None, label="anon"),
        url="/other-row/1/",
        model=OtherNoteModel,
        pk=1,
    )

    finding = checker.check(case)
    assert finding.verdict == "OK"

    with pytest.raises(PreconditionError) as info:
        check_preconditions(connection, OtherNoteModel, pk=1)
    assert "database alias 'default'" in str(info.value)

    with connections["other"].cursor() as cursor:
        cursor.execute(
            sql.SQL("ALTER POLICY {p} ON {t} USING (false)").format(
                p=sql.Identifier(OTHER_POLICY),
                t=sql.Identifier(OTHER_TABLE),
            )
        )

    with pytest.raises(ParityFailure) as failure:
        checker.check(case)
    assert failure.value.findings[0].verdict == "GAP"
