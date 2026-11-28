from types import SimpleNamespace

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.http import HttpResponse, JsonResponse
from django.urls import path
from psycopg import sql

from rlsparity import BYPASS_ROLE, Principal, ensure_roles
from rlsparity.probes import UnclassifiedStatusError, probe_view, probe_view_ids


def whoami(request):
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_user, current_setting('app.user_id', true)")
        current_user, user_id = cursor.fetchone()
    return JsonResponse(
        {"username": request.user.username, "current_user": current_user, "user_id": user_id}
    )


def object_view(request, pk):
    if request.user.is_anonymous or pk == 2:
        return HttpResponse(status=403)
    return HttpResponse(status=404 if pk == 3 else 200)


def status_view(request, code):
    return HttpResponse(status=code)


def list_view(request):
    return JsonResponse({"ids": [10, 20, 30]})


def denied_list_view(request):
    return HttpResponse(status=403)


def insert_view(request):
    with connection.cursor() as cursor:
        cursor.execute("INSERT INTO probe_widget (name) VALUES ('inserted')")
    return HttpResponse(status=201)


def echo_view(request):
    return HttpResponse(request.POST.get("body", ""), status=201)


def delete_view(request):
    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM probe_widget WHERE name = 'keep'")
    return HttpResponse(status=204)


urlpatterns = [
    path("whoami/", whoami),
    path("object/<int:pk>/", object_view),
    path("status/<int:code>/", status_view),
    path("list/", list_view),
    path("list/denied/", denied_list_view),
    path("insert/", insert_view),
    path("echo/", echo_view),
    path("delete/", delete_view),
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
def principals(db):
    ensure_roles(connection)
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL("GRANT SELECT ON auth_user TO {}").format(sql.Identifier(BYPASS_ROLE))
        )
    alice = User.objects.create_user("alice")
    return SimpleNamespace(
        alice=Principal(alice, label="alice"), anonymous=Principal(None, label="anonymous")
    )


@pytest.fixture
def widgets(db, principals):
    with connection.cursor() as cursor:
        cursor.execute("CREATE TABLE probe_widget (name text PRIMARY KEY)")
        cursor.execute(
            sql.SQL("GRANT SELECT, INSERT, DELETE ON probe_widget TO {}").format(
                sql.Identifier(BYPASS_ROLE)
            )
        )
    return principals


def widget_names():
    with connection.cursor() as cursor:
        cursor.execute("SELECT name FROM probe_widget ORDER BY name")
        return [name for (name,) in cursor.fetchall()]


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("url", "status", "allowed"),
    [("/object/1/", 200, True), ("/object/2/", 403, False), ("/object/3/", 404, False)],
)
def test_allowed_and_denied_statuses(client, principals, url, status, allowed):
    outcome = probe_view(client, connection, principals.alice, url, context=set_user_id)
    assert (outcome.allowed, outcome.status) == (allowed, status)


@pytest.mark.django_db
def test_request_runs_as_principal_under_bypass_role(client, principals):
    outcome = probe_view(client, connection, principals.alice, "/whoami/", context=set_user_id)
    assert outcome.response.json() == {
        "username": "alice",
        "current_user": BYPASS_ROLE,
        "user_id": str(principals.alice.user.pk),
    }


@pytest.mark.django_db
def test_anonymous_principal_is_logged_out(client, principals):
    client.force_login(principals.alice.user)
    outcome = probe_view(client, connection, principals.anonymous, "/whoami/", context=set_user_id)
    data = outcome.response.json()
    assert (data["username"], data["user_id"]) == ("", "")


@pytest.mark.django_db
@pytest.mark.parametrize("code", [301, 500])
def test_unclassified_status_raises(client, principals, code):
    with pytest.raises(UnclassifiedStatusError):
        probe_view(client, connection, principals.alice, f"/status/{code}/", context=set_user_id)


@pytest.mark.django_db
def test_unclassified_status_uses_the_label_fallback(client, principals):
    alice = principals.alice.user
    with pytest.raises(UnclassifiedStatusError) as info:
        probe_view(
            client, connection, Principal(alice, label=""), "/status/500/", context=set_user_id
        )
    assert str(info.value).startswith(f"user pk {alice.pk} got unclassified status 500")

    with pytest.raises(UnclassifiedStatusError) as info:
        probe_view(
            client, connection, Principal(None, label=""), "/status/500/", context=set_user_id
        )
    assert str(info.value).startswith("anonymous got unclassified status 500")


@pytest.mark.django_db
def test_status_sets_are_configurable(client, principals):
    allowed = probe_view(
        client,
        connection,
        principals.alice,
        "/status/403/",
        context=set_user_id,
        allowed_statuses=frozenset({403}),
        denied_statuses=frozenset({404}),
    )
    denied = probe_view(
        client,
        connection,
        principals.alice,
        "/status/418/",
        context=set_user_id,
        denied_statuses=frozenset({418}),
    )
    assert (allowed.allowed, denied.allowed) == (True, False)


@pytest.mark.django_db
def test_overlapping_status_sets_are_rejected(client, principals):
    with pytest.raises(ValueError):
        probe_view(
            client,
            connection,
            principals.alice,
            "/object/1/",
            allowed_statuses=frozenset({200}),
            denied_statuses=frozenset({200}),
        )


@pytest.mark.django_db
def test_list_probe_extracts_ids(client, principals):
    outcome = probe_view_ids(
        client,
        connection,
        principals.alice,
        "/list/",
        context=set_user_id,
        extract_ids=lambda response: response.json()["ids"],
    )
    assert (outcome.allowed, outcome.ids) == (True, frozenset({10, 20, 30}))


@pytest.mark.django_db
def test_list_probe_denied_returns_empty_ids(client, principals):
    calls = []
    outcome = probe_view_ids(
        client,
        connection,
        principals.alice,
        "/list/denied/",
        context=set_user_id,
        extract_ids=calls.append,
    )
    assert (outcome.allowed, outcome.ids, calls) == (False, frozenset(), [])


@pytest.mark.django_db
def test_post_insert_is_rolled_back(client, widgets):
    outcome = probe_view(
        client,
        connection,
        widgets.alice,
        "/insert/",
        method="post",
        context=set_user_id,
        allowed_statuses=frozenset({201}),
    )
    assert (outcome.allowed, outcome.status) == (True, 201)
    assert widget_names() == []


@pytest.mark.django_db
def test_delete_is_rolled_back(client, widgets):
    with connection.cursor() as cursor:
        cursor.execute("INSERT INTO probe_widget (name) VALUES ('keep')")

    outcome = probe_view(
        client,
        connection,
        widgets.alice,
        "/delete/",
        method="DELETE",
        context=set_user_id,
        allowed_statuses=frozenset({204}),
    )
    assert (outcome.allowed, outcome.status) == (True, 204)
    assert widget_names() == ["keep"]


@pytest.mark.django_db
def test_mutation_rolls_back_when_status_is_unclassified(client, widgets):
    with pytest.raises(UnclassifiedStatusError):
        probe_view(
            client, connection, widgets.alice, "/insert/", method="POST", context=set_user_id
        )
    assert widget_names() == []


@pytest.mark.django_db
def test_unsupported_method_is_rejected(client, widgets):
    with pytest.raises(ValueError, match="OPTIONS"):
        probe_view(
            client, connection, widgets.alice, "/list/", method="OPTIONS", context=set_user_id
        )
    with pytest.raises(TypeError, match="None"):
        probe_view(client, connection, widgets.alice, "/list/", method=None, context=set_user_id)


@pytest.mark.django_db
def test_post_forwards_data(client, widgets):
    outcome = probe_view(
        client,
        connection,
        widgets.alice,
        "/echo/",
        method="POST",
        data={"body": "payload"},
        context=set_user_id,
        allowed_statuses=frozenset({201}),
    )
    assert (outcome.allowed, outcome.status, outcome.response.content) == (True, 201, b"payload")
