from types import SimpleNamespace

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.http import HttpResponse
from django.urls import path
from psycopg import sql

from rlsparity import (
    BYPASS_ROLE,
    ENFORCED_ROLE,
    Case,
    NegativeControlFailed,
    Principal,
    ensure_roles,
)
from rlsparity.plugin import ParityChecker, ParityFailure

TABLE = "rlsparity_plugin_note"
POLICY = "rlsparity_plugin_note_owner"
CALLS = []


class NoteModel:
    class _meta:
        db_table = TABLE
        pk = SimpleNamespace(column="id")


def status_view(status):
    def view(request, pk):
        CALLS.append(pk)
        return HttpResponse(status=status)

    return view


urlpatterns = [
    path(f"{name}/<int:pk>/", status_view(status))
    for name, status in [("allow", 200), ("deny", 403), ("record", 200)]
]


@pytest.fixture(autouse=True)
def view_settings(settings):
    settings.ROOT_URLCONF = __name__
    settings.MIDDLEWARE = [
        "django.contrib.sessions.middleware.SessionMiddleware",
        "django.contrib.auth.middleware.AuthenticationMiddleware",
    ]
    settings.SESSION_ENGINE = "django.contrib.sessions.backends.signed_cookies"


def set_user_id(cursor, user):
    cursor.execute(
        "SELECT set_config('app.user_id', %s, true)", ["" if user is None else str(user.pk)]
    )


@pytest.fixture
def setup(db, client):
    CALLS.clear()
    ensure_roles(connection)
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL(
                "CREATE TABLE {t} (id integer PRIMARY KEY, owner_id integer NOT NULL);"
                "ALTER TABLE {t} ENABLE ROW LEVEL SECURITY;"
                "CREATE POLICY {p} ON {t} FOR SELECT "
                "USING (current_setting('app.user_id', true) = owner_id::text);"
                "GRANT USAGE ON SCHEMA public TO {enforced}, {bypass};"
                "GRANT SELECT ON {t} TO {enforced}, {bypass}"
            ).format(
                t=sql.Identifier(TABLE),
                p=sql.Identifier(POLICY),
                enforced=sql.Identifier(ENFORCED_ROLE),
                bypass=sql.Identifier(BYPASS_ROLE),
            )
        )

    alice = User.objects.create_user("alice")
    bob = User.objects.create_user("bob")
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL("INSERT INTO {} (id, owner_id) VALUES (1, %s), (2, %s)").format(
                sql.Identifier(TABLE)
            ),
            [alice.pk, bob.pk],
        )

    def make(**config):
        return ParityChecker(client, connection, config)

    return SimpleNamespace(alice=alice, bob=bob, make=make)


def case(principal, url, pk):
    return Case(principal=principal, url=url, model=NoteModel, pk=pk)


def test_gap_raises_with_message(setup):
    with pytest.raises(ParityFailure) as info:
        setup.make(context=set_user_id).check(
            case(Principal(setup.bob, label="bob"), "/allow/1/", 1)
        )

    message = str(info.value)
    assert "GAP" in message and "/allow/1/" in message and "bob" in message
    assert info.value.findings[0].is_failure


def test_stricter_returns_a_finding(setup):
    finding = setup.make(context=set_user_id).check(
        case(Principal(setup.alice, label="alice"), "/deny/1/", 1)
    )
    assert finding.verdict == "STRICTER"


def test_ok_returns_an_ok_finding(setup):
    finding = setup.make(context=set_user_id).check(
        case(Principal(setup.alice, label="alice"), "/allow/1/", 1)
    )
    assert finding.verdict == "OK"


def test_missing_row_fails_before_the_view(setup):
    with pytest.raises(NegativeControlFailed):
        setup.make(context=set_user_id).check(
            case(Principal(setup.alice, label="alice"), "/record/999/", 999)
        )
    assert CALLS == []


def test_context_error_leaves_the_transaction_usable(setup):
    calls = []

    def flaky_context(cursor, user):
        calls.append(user)
        if len(calls) == 1:
            raise RuntimeError("context failed")
        set_user_id(cursor, user)

    checker = setup.make(context=flaky_context)
    with pytest.raises(RuntimeError):
        checker.check(case(Principal(setup.alice, label="alice"), "/allow/1/", 1))
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_user = session_user")
        assert cursor.fetchone()[0] is True

    finding = checker.check(case(Principal(setup.alice, label="alice"), "/allow/1/", 1))
    assert finding.verdict == "OK"
