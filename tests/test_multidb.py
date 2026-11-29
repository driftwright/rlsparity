from types import SimpleNamespace

import pytest
from django.db import connection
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
    PreconditionError,
    Principal,
    check_preconditions,
    ensure_roles,
)

TABLE = "rlsparity_multidb_note"


class NoteModel:
    class _meta:
        db_table = TABLE
        pk = SimpleNamespace(column="id", to_python=int)


def allow_view(request, pk):
    return HttpResponse(status=200)


urlpatterns = [path("allow/<int:pk>/", allow_view)]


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
