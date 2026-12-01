import json
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import AnonymousUser, User
from django.db import connection
from django.http import HttpResponse, JsonResponse
from django.urls import path
from psycopg import sql

from rlsparity import (
    BYPASS_ROLE,
    ENFORCED_ROLE,
    Case,
    Grant,
    ListCase,
    MissingGrants,
    NegativeControlFailed,
    PreconditionError,
    Principal,
    RLSNotActive,
    RoleMissingWriteGrant,
    RoleOwnsTable,
    WriteCase,
    build_report,
    check_preconditions,
    check_write_privilege,
    ensure_roles,
)
from rlsparity.compare import compare, compare_ids
from rlsparity.identifiers import quoted_table, table_parts
from rlsparity.labels import principal_label
from rlsparity.plugin import (
    ERRORS,
    FINDINGS,
    MISSING_GRANTS,
    RECORDS,
    ParityChecker,
    ParityFailure,
    _error_message,
    pytest_sessionfinish,
    pytest_sessionstart,
    pytest_terminal_summary,
)
from rlsparity.probes import row_visible, visible_ids, write_allowed

TABLE = "rlsparity_plugin_note"
POLICY = "rlsparity_plugin_note_owner"
CALLS = []


class NoteModel:
    class _meta:
        db_table = TABLE
        pk = SimpleNamespace(column="id", to_python=int)


def status_view(status):
    def view(request, pk):
        CALLS.append(pk)
        return HttpResponse(status=status)

    return view


def anon_denied_view(request, pk):
    CALLS.append(pk)
    return HttpResponse(status=403 if request.user.is_anonymous else 200)


def insert_view(request, pk):
    CALLS.append(pk)
    if request.method != "POST":
        return HttpResponse(status=405)
    if request.user.is_anonymous:
        return HttpResponse(status=403)
    if "note" not in request.POST:
        return HttpResponse(status=400)
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL("INSERT INTO {} (id, owner_id) VALUES (%s, %s)").format(sql.Identifier(TABLE)),
            [99, int(request.POST.get("owner_id", request.user.pk))],
        )
    return HttpResponse(status=201)


def update_owner_view(request, owner, pk):
    if request.method not in ("PUT", "PATCH"):
        return HttpResponse(status=405)
    if request.user.is_anonymous:
        return HttpResponse(status=403)
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL("UPDATE {} SET owner_id = %s WHERE id = %s").format(sql.Identifier(TABLE)),
            [owner, pk],
        )
    return HttpResponse(status=204)


def delete_view(request, pk):
    if request.method != "DELETE":
        return HttpResponse(status=405)
    if request.user.is_anonymous:
        return HttpResponse(status=403)
    with connection.cursor() as cursor:
        cursor.execute(sql.SQL("DELETE FROM {} WHERE id = %s").format(sql.Identifier(TABLE)), [pk])
    return HttpResponse(status=204)


def _note_ids(owner_id=None):
    query = sql.SQL("SELECT id FROM {}").format(sql.Identifier(TABLE))
    if owner_id is not None:
        query += sql.SQL(" WHERE owner_id = %s")
        cursor_params = [owner_id]
    else:
        cursor_params = []
    with connection.cursor() as cursor:
        cursor.execute(query, cursor_params)
        return [row[0] for row in cursor.fetchall()]


def leaky_list_view(request):
    ids = _note_ids()
    return JsonResponse({"results": [{"id": pk, "title": f"note {pk}"} for pk in ids]})


def own_list_view(request):
    if request.user.is_anonymous:
        return HttpResponse(status=403)
    ids = _note_ids(request.user.pk)
    return JsonResponse({"results": [{"id": pk, "title": f"note {pk}"} for pk in ids]})


def denied_list_view(request):
    return HttpResponse(status=403)


def broken_list_view(request):
    return JsonResponse({"results": [{"id": "oops", "title": "broken"}]})


def nested_list_view(request):
    if request.user.is_anonymous:
        return HttpResponse(status=403)
    ids = _note_ids(request.user.pk)
    return JsonResponse({"data": {"items": [{"id": pk} for pk in ids]}})


def scalar_list_view(request):
    return JsonResponse({"results": 5})


urlpatterns = [
    path(f"{name}/<int:pk>/", status_view(status))
    for name, status in [("allow", 200), ("deny", 403), ("record", 200)]
] + [
    path("anon/<int:pk>/", anon_denied_view),
    path("insert/<int:pk>/", insert_view),
    path("write/update/<int:owner>/<int:pk>/", update_owner_view),
    path("write/delete/<int:pk>/", delete_view),
    path("list/leaky/", leaky_list_view),
    path("list/own/", own_list_view),
    path("list/denied/", denied_list_view),
    path("list/broken/", broken_list_view),
    path("list/nested/", nested_list_view),
    path("list/scalar/", scalar_list_view),
]


@pytest.fixture(autouse=True)
def clear_summary_state():
    for results in (FINDINGS, ERRORS, RECORDS, MISSING_GRANTS):
        results.clear()
    yield
    for results in (FINDINGS, ERRORS, RECORDS, MISSING_GRANTS):
        results.clear()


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
                "CREATE POLICY {p_select} ON {t} FOR SELECT "
                "USING (current_setting('app.user_id', true) = owner_id::text);"
                "CREATE POLICY {p_insert} ON {t} FOR INSERT "
                "WITH CHECK (current_setting('app.user_id', true) = owner_id::text);"
                "CREATE POLICY {p_update} ON {t} FOR UPDATE "
                "USING (current_setting('app.user_id', true) = owner_id::text) "
                "WITH CHECK (current_setting('app.user_id', true) = owner_id::text);"
                "CREATE POLICY {p_delete} ON {t} FOR DELETE "
                "USING (current_setting('app.user_id', true) = owner_id::text);"
                "GRANT USAGE ON SCHEMA public TO {enforced}, {bypass};"
                "GRANT SELECT, INSERT, UPDATE, DELETE ON {t} TO {enforced}, {bypass};"
                "GRANT SELECT ON auth_user TO {bypass}"
            ).format(
                t=sql.Identifier(TABLE),
                p_select=sql.Identifier(f"{POLICY}_select"),
                p_insert=sql.Identifier(f"{POLICY}_insert"),
                p_update=sql.Identifier(f"{POLICY}_update"),
                p_delete=sql.Identifier(f"{POLICY}_delete"),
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


def list_case(principal, url, ids="results.*.id", next_url=None):
    return ListCase(principal=principal, url=url, model=NoteModel, ids=ids, next_url=next_url)


def write_case(principal, url, *, pk=None, values=None, method="POST", data=None):
    return WriteCase(
        principal=principal,
        url=url,
        model=NoteModel,
        pk=pk,
        values=values,
        method=method,
        data=data,
    )


def _run_collecting_queries(call):
    """Run ``call`` and return its result plus every SQL string it executed."""
    queries = []

    def wrapper(execute, query, params, many, context):
        queries.append(str(query))
        return execute(query, params, many, context)

    with connection.execute_wrapper(wrapper):
        result = call()
    return result, queries


def _catalog_counts(queries):
    return tuple(
        sum(marker in query for query in queries)
        for marker in ("pg_roles", "pg_class", "pg_policy")
    )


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
    assert finding.method == "GET"


def test_post_gap_names_the_method(setup):
    checker = setup.make(context=set_user_id, allowed_statuses={201})
    with pytest.raises(ParityFailure) as info:
        checker.check(
            Case(
                principal=Principal(setup.bob, label="bob"),
                url="/insert/1/",
                model=NoteModel,
                pk=1,
                method="POST",
                data={"note": "hello"},
            )
        )

    finding = info.value.findings[0]
    assert finding.verdict == "GAP"
    assert finding.method == "POST"
    assert "POST /insert/1/" in str(info.value)


def test_post_writes_are_rolled_back(setup):
    checker = setup.make(context=set_user_id, allowed_statuses={201})
    finding = checker.check(
        Case(
            principal=Principal(setup.alice, label="alice"),
            url="/insert/1/",
            model=NoteModel,
            pk=1,
            method="POST",
            data={"note": "hello"},
        )
    )
    assert finding.verdict == "OK"

    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL("SELECT count(*) FROM {} WHERE id = %s").format(sql.Identifier(TABLE)),
            [99],
        )
        assert cursor.fetchone()[0] == 0


def test_post_error_names_the_method(setup):
    checker = setup.make(context=set_user_id, allowed_statuses={201})
    with pytest.raises(ParityFailure) as info:
        checker.check_all(
            [
                Case(
                    principal=Principal(setup.bob, label="bob"),
                    url="/insert/999/",
                    model=NoteModel,
                    pk=999,
                    method="post",
                    data={"note": "hello"},
                )
            ]
        )

    message = str(info.value)
    assert "ERROR  POST /insert/999/  as bob" in message
    assert "GET /insert/999/" not in message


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


def test_check_all_returns_ok_and_stricter(setup):
    findings = setup.make(context=set_user_id).check_all(
        [
            case(Principal(setup.alice, label="alice"), "/allow/1/", 1),
            case(Principal(setup.alice, label="alice"), "/deny/1/", 1),
        ]
    )
    assert [finding.verdict for finding in findings] == ["OK", "STRICTER"]


def test_check_all_continues_after_gap_and_error(setup):
    cases = [
        case(Principal(setup.bob, label="bob"), "/allow/1/", 1),
        case(Principal(setup.alice, label="alice"), "/record/999/", 999),
        case(Principal(setup.alice, label="alice"), "/allow/1/", 1),
    ]
    with pytest.raises(ParityFailure) as info:
        setup.make(context=set_user_id).check_all(cases)

    message = str(info.value)
    assert "GAP" in message
    assert "ERROR  GET /record/999/  as alice" in message
    assert "NegativeControlFailed" in message
    assert CALLS == [1, 1]

    ((error_case, error),) = info.value.errors
    assert error_case is cases[1]
    assert isinstance(error, NegativeControlFailed)
    assert ERRORS == [(cases[1], error)]

    with connection.cursor() as cursor:
        cursor.execute("SELECT current_user = session_user")
        assert cursor.fetchone()[0] is True


def test_check_logs_the_client_out_including_after_a_gap(setup):
    checker = setup.make(context=set_user_id)
    checker.check(case(Principal(setup.alice, label="alice"), "/allow/1/", 1))
    assert "_auth_user_id" not in checker.client.session

    with pytest.raises(ParityFailure):
        checker.check(case(Principal(setup.bob, label="bob"), "/allow/1/", 1))
    assert "_auth_user_id" not in checker.client.session


def test_anonymous_user_principal_is_treated_as_anonymous(setup):
    finding = setup.make(context=set_user_id).check(
        case(Principal(AnonymousUser(), label="anon"), "/anon/1/", 1)
    )
    assert finding.verdict == "OK"
    assert finding.principal == "anon"


def test_empty_label_falls_back_in_findings_and_errors(setup):
    with pytest.raises(ParityFailure) as info:
        setup.make(context=set_user_id).check_all(
            [
                case(Principal(setup.bob, label=""), "/allow/1/", 1),
                case(Principal(setup.alice, label=""), "/record/999/", 999),
            ]
        )

    message = str(info.value)
    assert f"as user pk {setup.bob.pk}\n" in message
    assert f"ERROR  GET /record/999/  as user pk {setup.alice.pk}" in message


def test_list_gap_raises_and_names_the_ids(setup):
    with pytest.raises(ParityFailure) as info:
        setup.make(context=set_user_id).check(
            list_case(Principal(setup.bob, label="bob"), "/list/leaky/")
        )

    message = str(info.value)
    assert "GAP" in message
    assert "GET /list/leaky/" in message
    assert "bob" in message
    assert "NoteModel" in message
    assert "leaked ids [1]" in message
    assert info.value.findings[0].leaked == [1]


def test_correct_list_is_ok(setup):
    def extract(response):
        return [row["id"] for row in response.json()["results"]]

    finding = setup.make(context=set_user_id).check(
        list_case(Principal(setup.bob, label="bob"), "/list/own/", extract)
    )

    assert finding.verdict == "OK"
    assert finding.view_ids == [2]
    assert finding.visible_ids == [2]


def test_callable_extractor_normalises_string_ids(setup):
    def extract(response):
        return [str(row["id"]) for row in response.json()["results"]]

    finding = setup.make(context=set_user_id).check(
        list_case(Principal(setup.bob, label="bob"), "/list/own/", extract)
    )

    assert finding.verdict == "OK"
    assert finding.view_ids == [2]


def test_denied_list_is_stricter_and_not_a_failure(setup):
    finding = setup.make(context=set_user_id).check(
        list_case(Principal(setup.bob, label="bob"), "/list/denied/")
    )

    assert finding.verdict == "STRICTER"
    assert finding.is_failure is False
    assert finding.view_ids == []
    assert finding.omitted == [2]
    assert "later page; pass next_url to check them" in finding.message


def test_stricter_list_with_next_url_omits_the_page_hint(setup):
    finding = setup.make(context=set_user_id).check(
        list_case(
            Principal(setup.bob, label="bob"), "/list/denied/", next_url=lambda response: None
        )
    )

    assert finding.verdict == "STRICTER"
    assert finding.omitted == [2]
    assert "later page" not in finding.message
    assert "next_url" not in finding.message


def test_denied_list_is_ok_when_the_policy_hides_everything(setup):
    finding = setup.make(context=set_user_id).check(
        list_case(Principal(None, label="anon"), "/list/denied/")
    )

    assert finding.verdict == "OK"
    assert finding.view_ids == []
    assert finding.visible_ids == []


def test_broken_ids_are_recorded_as_an_error(setup):
    checker = setup.make(context=set_user_id)
    cases = [list_case(Principal(setup.bob, label="bob"), "/list/broken/")]
    with pytest.raises(ParityFailure) as info:
        checker.check_all(cases)

    assert info.value.findings == []
    ((error_case, error),) = info.value.errors
    assert error_case is cases[0]
    assert isinstance(error, ValueError)
    assert "ERROR  GET /list/broken/  as bob" in str(info.value)
    assert "ValueError" in str(info.value)
    assert FINDINGS == []

    with connection.cursor() as cursor:
        cursor.execute("SELECT current_user = session_user")
        assert cursor.fetchone()[0] is True

    finding = checker.check(list_case(Principal(setup.alice, label="alice"), "/list/own/"))
    assert finding.verdict == "OK"


def test_nested_list_path_extracts_ids(setup):
    finding = setup.make(context=set_user_id).check(
        list_case(Principal(setup.bob, label="bob"), "/list/nested/", "data.items.*.id")
    )

    assert finding.verdict == "OK"
    assert finding.view_ids == [2]
    assert finding.visible_ids == [2]


@pytest.mark.parametrize(
    ("url", "ids", "fragment"),
    [
        ("/list/own/", "results.*.missing", "missing key 'missing'"),
        ("/list/scalar/", "results.*.id", "cannot iterate int with '*'"),
        ("/list/nested/", "data.items.id", "expected an object for 'id', got list"),
    ],
)
def test_bad_dotted_paths_are_recorded_as_errors(setup, url, ids, fragment):
    checker = setup.make(context=set_user_id)
    cases = [list_case(Principal(setup.bob, label="bob"), url, ids)]
    with pytest.raises(ParityFailure) as info:
        checker.check_all(cases)

    assert info.value.findings == []
    ((error_case, error),) = info.value.errors
    assert error_case is cases[0]
    assert isinstance(error, ValueError)
    assert fragment in str(error)
    assert FINDINGS == []
    assert ERRORS == [(cases[0], error)]


def test_list_case_logs_the_client_out(setup):
    checker = setup.make(context=set_user_id)
    finding = checker.check(list_case(Principal(setup.alice, label="alice"), "/list/own/"))
    assert finding.verdict == "OK"
    assert "_auth_user_id" not in checker.client.session

    with pytest.raises(ParityFailure):
        checker.check(list_case(Principal(setup.bob, label="bob"), "/list/leaky/"))
    assert "_auth_user_id" not in checker.client.session


def test_check_all_mixes_row_and_list_cases(setup):
    checker = setup.make(context=set_user_id)
    findings = checker.check_all(
        [
            case(Principal(setup.alice, label="alice"), "/allow/1/", 1),
            list_case(Principal(setup.alice, label="alice"), "/list/own/"),
        ]
    )
    assert [finding.verdict for finding in findings] == ["OK", "OK"]

    with pytest.raises(ParityFailure) as info:
        checker.check_all(
            [
                case(Principal(setup.alice, label="alice"), "/allow/1/", 1),
                list_case(Principal(setup.bob, label="bob"), "/list/leaky/"),
            ]
        )
    assert "GAP" in str(info.value)
    assert [finding.verdict for finding in info.value.findings] == ["GAP"]


def test_write_update_gap_raises(setup):
    checker = setup.make(context=set_user_id, allowed_statuses={201, 204})
    with pytest.raises(ParityFailure) as info:
        checker.check(
            write_case(
                Principal(setup.bob, label="bob"),
                f"/write/update/{setup.bob.pk}/1/",
                pk=1,
                values={"owner_id": setup.bob.pk},
                method="PUT",
            )
        )

    finding = info.value.findings[0]
    assert finding.verdict == "GAP"
    assert finding.operation == "update"
    assert (finding.view_allowed, finding.policy_allowed) == (True, False)
    assert finding.view_status == 204
    assert finding.method == "PUT"
    assert finding.model == "NoteModel"
    assert finding.pk == 1

    message = str(info.value)
    assert "GAP" in message
    assert f"PUT /write/update/{setup.bob.pk}/1/" in message
    assert "bob" in message
    assert "update of NoteModel.1" in message


def test_write_update_to_a_foreign_owner_is_a_gap(setup):
    checker = setup.make(context=set_user_id, allowed_statuses={201, 204})
    with pytest.raises(ParityFailure) as info:
        checker.check(
            write_case(
                Principal(setup.bob, label="bob"),
                "/write/update/0/2/",
                pk=2,
                values={"owner_id": 0},
                method="PUT",
            )
        )

    finding = info.value.findings[0]
    assert finding.verdict == "GAP"
    assert finding.policy_allowed is False
    assert "update of NoteModel.2" in str(info.value)


def test_write_delete_gap_raises(setup):
    checker = setup.make(context=set_user_id, allowed_statuses={201, 204})
    with pytest.raises(ParityFailure) as info:
        checker.check(
            write_case(
                Principal(setup.bob, label="bob"),
                "/write/delete/1/",
                pk=1,
                method="DELETE",
            )
        )

    finding = info.value.findings[0]
    assert finding.verdict == "GAP"
    assert finding.operation == "delete"
    assert finding.policy_allowed is False
    assert "DELETE /write/delete/1/" in str(info.value)
    assert "delete of NoteModel.1" in str(info.value)


def test_write_create_with_a_foreign_owner_is_a_gap(setup):
    checker = setup.make(context=set_user_id, allowed_statuses={201, 204})
    with pytest.raises(ParityFailure) as info:
        checker.check(
            write_case(
                Principal(setup.bob, label="bob"),
                "/insert/1/",
                values={"id": 99, "owner_id": 0},
                data={"note": "hello", "owner_id": "0"},
                method="POST",
            )
        )

    finding = info.value.findings[0]
    assert finding.verdict == "GAP"
    assert finding.operation == "insert"
    assert finding.policy_allowed is False
    assert "POST /insert/1/" in str(info.value)
    assert "the insert for bob" in str(info.value)


def test_matching_update_is_ok(setup):
    checker = setup.make(context=set_user_id, allowed_statuses={201, 204})
    finding = checker.check(
        write_case(
            Principal(setup.alice, label="alice"),
            f"/write/update/{setup.alice.pk}/1/",
            pk=1,
            values={"owner_id": setup.alice.pk},
            method="PUT",
        )
    )

    assert finding.verdict == "OK"
    assert (finding.view_allowed, finding.policy_allowed) == (True, True)
    assert finding.view_status == 204


def test_matching_denied_update_is_ok(setup):
    checker = setup.make(context=set_user_id, allowed_statuses={201, 204})
    finding = checker.check(
        write_case(
            Principal(setup.bob, label="bob"),
            "/deny/1/",
            pk=1,
            values={"owner_id": setup.bob.pk},
            method="PUT",
        )
    )

    assert finding.verdict == "OK"
    assert (finding.view_allowed, finding.policy_allowed) == (False, False)
    assert finding.view_status == 403


def test_write_stricter_is_reported_not_a_failure(setup):
    checker = setup.make(context=set_user_id, allowed_statuses={201, 204})
    finding = checker.check(
        write_case(
            Principal(setup.alice, label="alice"),
            "/deny/1/",
            pk=1,
            values={"owner_id": setup.alice.pk},
            method="PUT",
        )
    )

    assert finding.verdict == "STRICTER"
    assert finding.is_failure is False
    assert (finding.view_allowed, finding.policy_allowed) == (False, True)
    assert finding.view_status == 403
    assert "policy allows the update of NoteModel.1 for alice" in finding.message


def test_operation_defaults_from_the_method(setup):
    checker = setup.make(context=set_user_id, allowed_statuses={201, 204})
    findings = checker.check_all(
        [
            write_case(
                Principal(setup.alice, label="alice"),
                f"/write/update/{setup.alice.pk}/1/",
                pk=1,
                values={"owner_id": setup.alice.pk},
                method="PUT",
            ),
            write_case(
                Principal(setup.bob, label="bob"),
                "/write/delete/2/",
                pk=2,
                method="DELETE",
            ),
        ]
    )

    assert [finding.verdict for finding in findings] == ["OK", "OK"]
    assert [finding.operation for finding in findings] == ["update", "delete"]


def test_operation_override_beats_the_method(setup):
    checker = setup.make(context=set_user_id, allowed_statuses={201, 204})
    with pytest.raises(ParityFailure) as info:
        checker.check(
            WriteCase(
                principal=Principal(setup.bob, label="bob"),
                url="/insert/1/",
                model=NoteModel,
                pk=1,
                values={"id": 99, "owner_id": setup.bob.pk},
                method="POST",
                data={"note": "hello", "owner_id": str(setup.bob.pk)},
                operation="update",
            )
        )

    finding = info.value.findings[0]
    assert finding.verdict == "GAP"
    assert finding.operation == "update"
    assert (finding.view_allowed, finding.policy_allowed) == (True, False)


def test_invalid_operation_and_get_method_are_errors(setup):
    checker = setup.make(context=set_user_id, allowed_statuses={201, 204})
    cases = [
        WriteCase(
            principal=Principal(setup.alice, label="alice"),
            url="/write/update/1/1/",
            model=NoteModel,
            pk=1,
            values={"owner_id": setup.alice.pk},
            method="PUT",
            operation="select",
        ),
        WriteCase(
            principal=Principal(setup.alice, label="alice"),
            url="/write/update/1/1/",
            model=NoteModel,
            pk=1,
            method="GET",
        ),
    ]
    with pytest.raises(ParityFailure) as info:
        checker.check_all(cases)

    assert info.value.findings == []
    assert [type(error) for _, error in info.value.errors] == [ValueError, ValueError]
    assert "unsupported write operation 'select'" in str(info.value.errors[0][1])
    assert "for method 'GET'" in str(info.value.errors[1][1])


def test_write_cases_do_not_mutate_the_database(setup):
    checker = setup.make(context=set_user_id, allowed_statuses={201, 204})
    with pytest.raises(ParityFailure) as info:
        checker.check(
            write_case(
                Principal(setup.bob, label="bob"),
                f"/write/update/{setup.bob.pk}/1/",
                pk=1,
                values={"owner_id": setup.bob.pk},
                method="PUT",
            )
        )
    assert info.value.findings[0].verdict == "GAP"

    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL("SELECT owner_id FROM {} WHERE id = %s").format(sql.Identifier(TABLE)),
            [1],
        )
        assert cursor.fetchone()[0] == setup.alice.pk
        cursor.execute("SELECT current_user = session_user")
        assert cursor.fetchone()[0] is True


def test_write_case_state_is_clean_after_an_error(setup):
    checker = setup.make(context=set_user_id, allowed_statuses={201, 204})
    bad = write_case(
        Principal(setup.bob, label="bob"),
        "/insert/1/",
        values={"id": 99, "owner_id": setup.bob.pk},
        data={"owner_id": str(setup.bob.pk)},
        method="POST",
    )
    with pytest.raises(ParityFailure) as info:
        checker.check_all([bad])

    assert info.value.findings == []
    ((error_case, error),) = info.value.errors
    assert error_case is bad
    assert "unclassified status 400" in str(error)

    with connection.cursor() as cursor:
        cursor.execute("SELECT current_user = session_user")
        assert cursor.fetchone()[0] is True

    finding = checker.check(
        write_case(
            Principal(setup.alice, label="alice"),
            f"/write/update/{setup.alice.pk}/1/",
            pk=1,
            values={"owner_id": setup.alice.pk},
            method="PUT",
        )
    )
    assert finding.verdict == "OK"


def test_missing_write_grant_is_a_precondition_error(setup):
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL("REVOKE UPDATE ON {} FROM {}").format(
                sql.Identifier(TABLE), sql.Identifier(ENFORCED_ROLE)
            )
        )

    checker = setup.make(context=set_user_id, allowed_statuses={201, 204})
    with pytest.raises(RoleMissingWriteGrant) as info:
        checker.check(
            write_case(
                Principal(setup.alice, label="alice"),
                f"/write/update/{setup.alice.pk}/1/",
                pk=1,
                values={"owner_id": setup.alice.pk},
                method="PUT",
            )
        )

    message = str(info.value)
    assert f"GRANT UPDATE ON {TABLE} TO {ENFORCED_ROLE}" in message


def test_check_all_mixes_row_list_and_write_cases(setup):
    checker = setup.make(context=set_user_id, allowed_statuses={200, 201, 204})
    findings = checker.check_all(
        [
            case(Principal(setup.alice, label="alice"), "/allow/1/", 1),
            list_case(Principal(setup.alice, label="alice"), "/list/own/"),
            write_case(
                Principal(setup.alice, label="alice"),
                f"/write/update/{setup.alice.pk}/1/",
                pk=1,
                values={"owner_id": setup.alice.pk},
                method="PUT",
            ),
        ]
    )

    assert [finding.verdict for finding in findings] == ["OK", "OK", "OK"]
    assert [getattr(finding, "operation", None) for finding in findings] == [
        None,
        None,
        "update",
    ]


def test_check_all_runs_table_preconditions_once_per_table(setup):
    cases = [
        case(Principal(setup.alice, label="alice"), "/allow/1/", 1),
        case(Principal(setup.alice, label="alice"), "/allow/1/", 1),
        case(Principal(setup.alice, label="alice"), "/allow/1/", 1),
    ]
    checker = setup.make(context=set_user_id)
    findings, queries = _run_collecting_queries(lambda: checker.check_all(cases))

    assert _catalog_counts(queries) == (1, 1, 1)

    separate = [setup.make(context=set_user_id).check(checked_case) for checked_case in cases]
    assert findings == separate


@pytest.mark.parametrize(
    "checked_case",
    [
        case(Principal(None, label="anon"), "/allow/1/", 1),
        list_case(Principal(None, label="anon"), "/list/own/"),
    ],
)
def test_check_all_reports_a_table_precondition_failure_for_every_case(setup, checked_case):
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL("ALTER TABLE {} DISABLE ROW LEVEL SECURITY").format(sql.Identifier(TABLE))
        )

    cases = [checked_case, checked_case, checked_case]
    with pytest.raises(ParityFailure) as info:
        setup.make(context=set_user_id).check_all(cases)

    assert info.value.findings == []
    assert [error_case for error_case, _ in info.value.errors] == cases
    assert [type(error) for _, error in info.value.errors] == [RLSNotActive] * 3


def test_plain_detail_check_keeps_the_original_role_switches(setup):
    checked_case = case(Principal(setup.alice, label="alice"), "/allow/1/", 1)

    _, queries = _run_collecting_queries(
        lambda: setup.make(context=set_user_id).check(checked_case)
    )

    assert sum("SET LOCAL ROLE" in query for query in queries) == 4


def test_separate_checks_each_run_table_preconditions(setup):
    checker = setup.make(context=set_user_id)
    checked_case = case(Principal(setup.alice, label="alice"), "/allow/1/", 1)

    def run():
        checker.check(checked_case)
        checker.check(checked_case)

    _, queries = _run_collecting_queries(run)
    assert _catalog_counts(queries) == (2, 2, 2)


def test_write_case_logs_the_client_out(setup):
    checker = setup.make(context=set_user_id, allowed_statuses={201, 204})
    finding = checker.check(
        write_case(
            Principal(setup.alice, label="alice"),
            f"/write/update/{setup.alice.pk}/1/",
            pk=1,
            values={"owner_id": setup.alice.pk},
            method="PUT",
        )
    )
    assert finding.verdict == "OK"
    assert "_auth_user_id" not in checker.client.session

    with pytest.raises(ParityFailure):
        checker.check(
            write_case(
                Principal(setup.bob, label="bob"),
                "/write/delete/1/",
                pk=1,
                method="DELETE",
            )
        )
    assert "_auth_user_id" not in checker.client.session


def test_reported_grants_make_check_pass(setup):
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL("REVOKE SELECT ON {} FROM {}, {}").format(
                sql.Identifier(TABLE),
                sql.Identifier(ENFORCED_ROLE),
                sql.Identifier(BYPASS_ROLE),
            )
        )

    checker = setup.make(context=set_user_id)
    checked_case = case(Principal(setup.alice, label="alice"), "/allow/1/", 1)
    with pytest.raises(PreconditionError):
        checker.check(checked_case)

    grants = checker.missing_grants([checked_case])
    assert [grant.sql for grant in grants] == [
        f'GRANT SELECT ON "{TABLE}" TO "{ENFORCED_ROLE}"',
        f'GRANT SELECT ON "{TABLE}" TO "{BYPASS_ROLE}"',
    ]
    with connection.cursor() as cursor:
        for grant in grants:
            cursor.execute(grant.sql)

    finding = checker.check(checked_case)
    assert finding.verdict == "OK"
    assert checker.missing_grants([checked_case]) == []


def test_principal_label_uses_a_provided_label():
    assert principal_label(Principal(SimpleNamespace(pk=1), label="alice")) == "alice"


@pytest.mark.parametrize("label", [None, ""])
def test_principal_label_falls_back_when_the_label_is_missing(label):
    assert principal_label(Principal(SimpleNamespace(pk=7), label=label)) == "user pk 7"
    assert principal_label(Principal(None, label=label)) == "anonymous"


def test_package_exports():
    import rlsparity

    for name in (
        "ParityFailure", "Principal", "Case", "row_visible", "visible_ids",
        "probe_view", "probe_view_ids", "Finding", "compare",
        "ListCase", "ListFinding", "compare_ids",
        "WriteCase", "WriteFinding", "compare_write", "write_allowed",
        "check_write_privilege", "RoleMissingWriteGrant",
    ):  # fmt: skip
        assert name in rlsparity.__all__
        assert getattr(rlsparity, name) is not None


class Reporter:
    def __init__(self, config=None):
        self.lines = []
        self.config = config

    def write_sep(self, sep, title):
        self.lines.append(title)

    def write_line(self, line):
        self.lines.append(line)


def summary_case(url="/error/"):
    return Case(principal=Principal(None, label="alice"), url=url, model=NoteModel, pk=1)


def test_summary_lists_counts_and_stricter_findings():
    FINDINGS.extend(
        [
            compare(True, True, url="/ok/"),
            compare(False, True, url="/stricter/", method="GET", principal="bob"),
            compare(True, False, url="/gap/", method="GET", principal="bob"),
        ]
    )
    reporter = Reporter()
    pytest_terminal_summary(reporter)

    assert reporter.lines[0] == "rlsparity"
    assert reporter.lines[1] == "3 cases checked: 1 gap, 1 stricter, 1 ok, 0 errored"
    assert any("STRICTER" in line for line in reporter.lines[2:])

    FINDINGS.clear()
    empty = Reporter()
    pytest_terminal_summary(empty)
    assert empty.lines == []


def test_summary_counts_list_findings():
    FINDINGS.extend(
        [
            compare_ids([1], [1], url="/ok/"),
            compare_ids([1], [1, 2], url="/stricter/", method="GET", principal="bob"),
            compare_ids([1, 3], [1], url="/gap/", method="GET", principal="bob"),
        ]
    )
    reporter = Reporter()
    pytest_terminal_summary(reporter)

    assert reporter.lines[0] == "rlsparity"
    assert reporter.lines[1] == "3 cases checked: 1 gap, 1 stricter, 1 ok, 0 errored"
    assert any("omitted ids [2]" in line for line in reporter.lines[2:])


def test_summary_includes_ok_rows_from_the_ini_option():
    FINDINGS.append(compare(True, True, url="/ok/"))
    RECORDS.append(FINDINGS[-1])
    config = SimpleNamespace(
        option=SimpleNamespace(verbose=0),
        getoption=lambda name: False,
        getini=lambda name: name == "rlsparity_all",
    )
    reporter = Reporter(config)
    pytest_terminal_summary(reporter)

    assert any(line.startswith("OK") for line in reporter.lines[2:])


def test_summary_counts_errors_alongside_findings():
    FINDINGS.append(compare(True, True, url="/ok/"))
    ERRORS.extend(
        [
            (summary_case("/error/1/"), RuntimeError("boom")),
            (summary_case("/error/2/"), ValueError("bad")),
        ]
    )
    reporter = Reporter()
    pytest_terminal_summary(reporter)

    assert reporter.lines[0] == "rlsparity"
    assert reporter.lines[1] == "3 cases checked: 0 gap, 0 stricter, 1 ok, 2 errored"
    assert any("RuntimeError: boom" in line for line in reporter.lines[2:])


def test_summary_prints_when_only_errors_are_recorded():
    ERRORS.append((summary_case(), RuntimeError("boom")))
    reporter = Reporter()
    pytest_terminal_summary(reporter)

    assert reporter.lines[0] == "rlsparity"
    assert reporter.lines[1] == "1 cases checked: 0 gap, 0 stricter, 0 ok, 1 errored"
    assert any("RuntimeError: boom" in line for line in reporter.lines[2:])


def test_error_message_matches_the_report_module():
    from rlsparity.report import error_case_message

    case = summary_case()
    error = RuntimeError("boom")

    assert _error_message(case, error) == error_case_message(case, error)
    assert _error_message(case, error) == (
        "ERROR  GET /error/  as alice\n       RuntimeError: boom"
    )


class FakeConfig:
    def __init__(
        self,
        report=None,
        fail_on_stricter=False,
        ini=None,
        unused=None,
        unused_ignore=None,
        fail_on_unused=False,
    ):
        self.report = report
        self.fail_on_stricter = fail_on_stricter
        self.ini = ini or {}
        self.unused = unused
        self.unused_ignore = unused_ignore
        self.fail_on_unused = fail_on_unused
        self.option = SimpleNamespace(verbose=0)

    def getoption(self, name):
        if name == "--rlsparity-report":
            return self.report
        if name == "--rlsparity-fail-on-stricter":
            return self.fail_on_stricter
        if name == "--rlsparity-fail-on-unused":
            return self.fail_on_unused
        if name == "--rlsparity-unused" and self.unused is not None:
            return self.unused
        if name == "--rlsparity-unused-ignore" and self.unused_ignore is not None:
            return self.unused_ignore
        raise KeyError(name)

    def getini(self, name):
        if name in self.ini:
            return self.ini[name]
        raise KeyError(name)


class FakeSession:
    def __init__(
        self,
        report=None,
        fail_on_stricter=False,
        ini=None,
        unused=None,
        unused_ignore=None,
        fail_on_unused=False,
    ):
        self.config = FakeConfig(
            report, fail_on_stricter, ini, unused, unused_ignore, fail_on_unused
        )
        self.exitstatus = 0


def _unused_view(request):
    raise AssertionError("unused candidates are only listed")


def _unused_patterns():
    return [
        path("notes/<int:pk>/", _unused_view, name="notes:note-detail"),
        path("notes/other/", _unused_view, name="notes:other-list"),
    ]


def _unused_item(route, name, kind):
    return {
        "route": route,
        "name": name,
        "kind": kind,
        "view": f"{_unused_view.__module__}.{_unused_view.__qualname__}",
    }


def test_build_report_omits_unused_by_default_and_appends_it_when_given():
    from rlsparity.discover import PathCandidate

    candidate = PathCandidate("/notes/other/", "notes:other-list", "list", "notes.views.other")

    assert list(build_report([])) == [
        "version",
        "summary",
        "cases",
        "mismatches",
        "missing_grants",
    ]
    report = build_report([], unused=[candidate])
    assert list(report) == ["version", "summary", "cases", "mismatches", "missing_grants", "unused"]
    assert report["unused"] == [
        {
            "route": "/notes/other/",
            "name": "notes:other-list",
            "kind": "list",
            "view": "notes.views.other",
        }
    ]
    assert build_report([], unused=[])["unused"] == []


def test_sessionfinish_omits_unused_without_the_option(tmp_path):
    path_obj = tmp_path / "report.json"

    pytest_sessionfinish(FakeSession(str(path_obj)), 0)

    assert "unused" not in json.loads(path_obj.read_text(encoding="utf-8"))


def test_sessionfinish_writes_unused_candidates_from_the_cli_option(tmp_path):
    finding = compare(True, True, url="/notes/12/")
    FINDINGS.append(finding)
    RECORDS.append(finding)
    path_obj = tmp_path / "report.json"

    pytest_sessionfinish(FakeSession(str(path_obj), unused=_unused_patterns()), 0)

    report = json.loads(path_obj.read_text(encoding="utf-8"))
    assert list(report)[-2:] == ["missing_grants", "unused"]
    assert report["unused"] == [_unused_item("/notes/other/", "notes:other-list", "list")]
    assert report["summary"] == {"cases": 1, "gap": 0, "stricter": 0, "ok": 1, "errored": 0}
    assert report["cases"][0]["verdict"] == "OK"


def test_sessionfinish_writes_unused_candidates_from_the_ini_option(tmp_path):
    path_obj = tmp_path / "report.json"
    ini = {"rlsparity_report": str(path_obj), "rlsparity_unused": _unused_patterns()}

    pytest_sessionfinish(FakeSession(ini=ini), 0)

    report = json.loads(path_obj.read_text(encoding="utf-8"))
    assert [candidate["route"] for candidate in report["unused"]] == [
        "/notes/<int:pk>/",
        "/notes/other/",
    ]


def test_sessionfinish_unused_keeps_default_admin_and_static_ignores(tmp_path):
    patterns = [
        path("admin/", _unused_view, name="admin:index"),
        path("static/<path:path>", _unused_view, name="static"),
        path("notes/", _unused_view, name="notes:note-list"),
    ]
    path_obj = tmp_path / "report.json"

    pytest_sessionfinish(FakeSession(str(path_obj), unused=patterns), 0)

    report = json.loads(path_obj.read_text(encoding="utf-8"))
    assert [candidate["route"] for candidate in report["unused"]] == ["/notes/"]


def test_sessionfinish_writes_an_empty_unused_list_when_nothing_is_unused(tmp_path):
    finding = compare(True, True, url="/notes/12/")
    FINDINGS.append(finding)
    RECORDS.append(finding)
    patterns = [path("notes/<int:pk>/", _unused_view, name="notes:note-detail")]
    path_obj = tmp_path / "report.json"

    pytest_sessionfinish(FakeSession(str(path_obj), unused=patterns), 0)

    assert json.loads(path_obj.read_text(encoding="utf-8"))["unused"] == []


def test_sessionfinish_omits_unused_when_the_urlconf_cannot_load(tmp_path):
    path_obj = tmp_path / "report.json"

    pytest_sessionfinish(FakeSession(str(path_obj), unused="rlsparity_missing_urlconf"), 0)

    report = json.loads(path_obj.read_text(encoding="utf-8"))
    assert "unused" not in report
    assert report["version"] == 1


def _record_used_notes_url():
    FINDINGS.append(compare(True, True, url="/notes/12/"))


def test_sessionfinish_fails_unused_run_with_the_cli_flag():
    _record_used_notes_url()
    session = FakeSession(unused=_unused_patterns(), fail_on_unused=True)

    pytest_sessionfinish(session, 0)

    assert session.exitstatus == pytest.ExitCode.TESTS_FAILED


def test_sessionfinish_fails_unused_run_from_the_ini():
    _record_used_notes_url()
    ini = {"rlsparity_unused": _unused_patterns(), "rlsparity_fail_on_unused": True}
    session = FakeSession(ini=ini)

    pytest_sessionfinish(session, 0)

    assert session.exitstatus == pytest.ExitCode.TESTS_FAILED


def test_sessionfinish_keeps_unused_run_successful_without_the_flag():
    _record_used_notes_url()
    session = FakeSession(unused=_unused_patterns())

    pytest_sessionfinish(session, 0)

    assert session.exitstatus == 0


def test_sessionfinish_fail_on_unused_is_a_noop_without_the_unused_report():
    _record_used_notes_url()
    session = FakeSession(fail_on_unused=True)

    pytest_sessionfinish(session, 0)

    assert session.exitstatus == 0


def test_sessionfinish_keeps_fully_covered_run_successful_with_the_flag():
    _record_used_notes_url()
    patterns = [path("notes/<int:pk>/", _unused_view, name="notes:note-detail")]
    session = FakeSession(unused=patterns, fail_on_unused=True)

    pytest_sessionfinish(session, 0)

    assert session.exitstatus == 0


def test_sessionfinish_does_not_change_a_failed_unused_run():
    _record_used_notes_url()
    session = FakeSession(unused=_unused_patterns(), fail_on_unused=True)
    session.exitstatus = pytest.ExitCode.TESTS_FAILED

    pytest_sessionfinish(session, pytest.ExitCode.TESTS_FAILED)

    assert session.exitstatus == pytest.ExitCode.TESTS_FAILED


def test_sessionfinish_fail_on_unused_ignores_an_unloadable_urlconf():
    session = FakeSession(unused="rlsparity_missing_urlconf", fail_on_unused=True)

    pytest_sessionfinish(session, 0)

    assert session.exitstatus == 0


REPORT_GAP_MESSAGE = (
    "GAP  GET /gap/  as bob\n"
    "     view returned 200 with RLS bypassed; policy hides m.Note.1 from bob under RLS"
)


def test_sessionfinish_writes_the_report_even_when_tests_failed(tmp_path):
    finding = compare(
        True, False, url="/gap/", principal="bob", method="GET",
        view_status=200, model="m.Note", pk=1,
    )  # fmt: skip
    FINDINGS.append(finding)
    RECORDS.append(finding)
    path = tmp_path / "out" / "report.json"

    pytest_sessionfinish(FakeSession(str(path)), 1)

    assert json.loads(path.read_text(encoding="utf-8")) == {
        "version": 1,
        "summary": {"cases": 1, "gap": 1, "stricter": 0, "ok": 0, "errored": 0},
        "cases": [
            {
                "kind": "detail",
                "verdict": "GAP",
                "method": "GET",
                "url": "/gap/",
                "principal": "bob",
                "model": "m.Note",
                "view_status": 200,
                "message": REPORT_GAP_MESSAGE,
                "pk": 1,
                "view_allowed": True,
                "row_visible": False,
            }
        ],
        "mismatches": [{"index": 0, "verdict": "GAP", "message": REPORT_GAP_MESSAGE}],
        "missing_grants": [],
    }


def test_sessionfinish_writes_nothing_without_the_option(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    pytest_sessionfinish(FakeSession(None), 0)

    assert list(tmp_path.iterdir()) == []


def test_sessionfinish_writes_a_zero_case_report(tmp_path):
    path = tmp_path / "empty.json"

    pytest_sessionfinish(FakeSession(str(path)), 0)

    assert json.loads(path.read_text(encoding="utf-8")) == {
        "version": 1,
        "summary": {"cases": 0, "gap": 0, "stricter": 0, "ok": 0, "errored": 0},
        "cases": [],
        "mismatches": [],
        "missing_grants": [],
    }


def test_sessionfinish_writes_a_report_from_the_ini_path(tmp_path):
    path = tmp_path / "ini-report.json"

    pytest_sessionfinish(FakeSession(ini={"rlsparity_report": str(path)}), 0)

    assert json.loads(path.read_text(encoding="utf-8"))["version"] == 1


def test_sessionfinish_cli_report_path_wins_over_the_ini(tmp_path):
    cli_path = tmp_path / "cli-report.json"
    ini_path = tmp_path / "ini-report.json"

    pytest_sessionfinish(
        FakeSession(report=str(cli_path), ini={"rlsparity_report": str(ini_path)}), 0
    )

    assert cli_path.exists()
    assert not ini_path.exists()


def test_summary_names_the_report_path(tmp_path):
    FINDINGS.append(compare(False, True, url="/stricter/", method="GET", principal="bob"))
    path = tmp_path / "report.json"
    config = SimpleNamespace(
        option=SimpleNamespace(verbose=0),
        getoption=lambda name: str(path) if name == "--rlsparity-report" else False,
        getini=lambda name: "",
    )
    reporter = Reporter(config)

    pytest_terminal_summary(reporter)

    assert reporter.lines[-1] == f"JSON report written to {path}"


def test_summary_names_the_ini_report_path(tmp_path):
    FINDINGS.append(compare(False, True, url="/stricter/", method="GET", principal="bob"))
    path = tmp_path / "ini-report.json"
    config = SimpleNamespace(
        option=SimpleNamespace(verbose=0),
        getoption=lambda name: None,
        getini=lambda name: str(path) if name == "rlsparity_report" else False,
    )
    reporter = Reporter(config)

    pytest_terminal_summary(reporter)

    assert reporter.lines[-1] == f"JSON report written to {path}"


def _record_ok_and_stricter():
    FINDINGS.extend(
        [
            compare(True, True, url="/ok/"),
            compare(False, True, url="/stricter/", method="GET", principal="bob"),
        ]
    )


def test_sessionfinish_keeps_ok_and_stricter_successful_without_the_flag():
    _record_ok_and_stricter()
    session = FakeSession()

    pytest_sessionfinish(session, 0)

    assert session.exitstatus == 0


def test_sessionfinish_fails_an_ok_and_stricter_run_with_the_flag():
    _record_ok_and_stricter()
    session = FakeSession(fail_on_stricter=True)

    pytest_sessionfinish(session, 0)

    assert session.exitstatus == pytest.ExitCode.TESTS_FAILED


def test_sessionfinish_fails_an_ok_and_stricter_run_from_the_ini():
    _record_ok_and_stricter()
    session = FakeSession(ini={"rlsparity_fail_on_stricter": True})

    pytest_sessionfinish(session, 0)

    assert session.config.option.verbose == 0
    assert session.exitstatus == pytest.ExitCode.TESTS_FAILED


def test_sessionfinish_keeps_stricter_successful_with_the_ini_off():
    _record_ok_and_stricter()
    session = FakeSession(ini={"rlsparity_fail_on_stricter": False})

    pytest_sessionfinish(session, 0)

    assert session.exitstatus == 0


def test_sessionfinish_does_not_override_a_failed_run():
    _record_ok_and_stricter()
    session = FakeSession(fail_on_stricter=True)
    session.exitstatus = pytest.ExitCode.TESTS_FAILED

    pytest_sessionfinish(session, pytest.ExitCode.TESTS_FAILED)

    assert session.exitstatus == pytest.ExitCode.TESTS_FAILED


def test_sessionstart_clears_the_report_state():
    FINDINGS.append(compare(True, True, url="/ok/"))
    ERRORS.append((summary_case(), RuntimeError("boom")))
    RECORDS.append(compare(True, True, url="/ok/"))
    MISSING_GRANTS.append(Grant("rlsparity_enforced", "SELECT", "table", TABLE))

    pytest_sessionstart(None)

    assert FINDINGS == []
    assert ERRORS == []
    assert RECORDS == []
    assert MISSING_GRANTS == []


def test_check_all_records_cases_in_checked_order(setup):
    cases = [
        case(Principal(setup.bob, label="bob"), "/allow/1/", 1),
        case(Principal(setup.alice, label="alice"), "/record/999/", 999),
        case(Principal(setup.alice, label="alice"), "/allow/1/", 1),
    ]
    with pytest.raises(ParityFailure):
        setup.make(context=set_user_id).check_all(cases)

    report = build_report(RECORDS, MISSING_GRANTS)

    assert [entry["verdict"] for entry in report["cases"]] == ["GAP", "ERROR", "OK"]
    assert report["summary"]["cases"] == len(FINDINGS) + len(ERRORS)


def test_missing_grants_calls_are_collected_for_the_report(setup):
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL("REVOKE SELECT ON {} FROM {}, {}").format(
                sql.Identifier(TABLE),
                sql.Identifier(ENFORCED_ROLE),
                sql.Identifier(BYPASS_ROLE),
            )
        )

    checker = setup.make(context=set_user_id)
    checker.missing_grants([case(Principal(setup.alice, label="alice"), "/allow/1/", 1)])

    report = build_report(RECORDS, MISSING_GRANTS)

    assert report["missing_grants"] == [
        {
            "role": ENFORCED_ROLE,
            "privilege": "SELECT",
            "kind": "table",
            "name": TABLE,
            "sql": f'GRANT SELECT ON "{TABLE}" TO "{ENFORCED_ROLE}"',
        },
        {
            "role": BYPASS_ROLE,
            "privilege": "SELECT",
            "kind": "table",
            "name": TABLE,
            "sql": f'GRANT SELECT ON "{TABLE}" TO "{BYPASS_ROLE}"',
        },
    ]


def test_missing_grants_errors_are_collected_for_the_report(setup):
    grant = Grant("rlsparity_enforced", "SELECT", "table", TABLE)

    def missing(cursor, user):
        raise MissingGrants([grant])

    with pytest.raises(ParityFailure):
        setup.make(context=missing).check_all(
            [case(Principal(setup.alice, label="alice"), "/allow/1/", 1)]
        )

    report = build_report(RECORDS, MISSING_GRANTS)

    assert report["missing_grants"] == [
        {
            "role": "rlsparity_enforced",
            "privilege": "SELECT",
            "kind": "table",
            "name": TABLE,
            "sql": f'GRANT SELECT ON "{TABLE}" TO "rlsparity_enforced"',
        }
    ]


SCHEMA = "rlsparity_policy_schema"
QUALIFIED_TABLE = f"{SCHEMA}.note"
LOUD = "rlsparity_Loud"


@pytest.fixture
def qualified_notes(db):
    ensure_roles(connection)
    with connection.cursor() as cursor:
        cursor.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(SCHEMA)))
        cursor.execute(
            sql.SQL(
                "CREATE TABLE {}.{} (id integer PRIMARY KEY, owner_id integer NOT NULL)"
            ).format(sql.Identifier(SCHEMA), sql.Identifier("note"))
        )
        cursor.execute(
            sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(
                sql.Identifier(SCHEMA, "note")
            )
        )
        cursor.execute(
            sql.SQL("CREATE POLICY {} ON {} FOR ALL USING (true) WITH CHECK (true)").format(
                sql.Identifier("policy_schema_note"), sql.Identifier(SCHEMA, "note")
            )
        )
        cursor.execute(
            sql.SQL("GRANT USAGE ON SCHEMA {} TO {}, {}").format(
                sql.Identifier(SCHEMA), sql.Identifier(ENFORCED_ROLE), sql.Identifier(BYPASS_ROLE)
            )
        )
        cursor.execute(
            sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON {} TO {}, {}").format(
                sql.Identifier(SCHEMA, "note"),
                sql.Identifier(ENFORCED_ROLE),
                sql.Identifier(BYPASS_ROLE),
            )
        )
        cursor.execute(
            sql.SQL("INSERT INTO {} (id, owner_id) VALUES (1, 10)").format(
                sql.Identifier(SCHEMA, "note")
            )
        )
    return SimpleNamespace(
        _meta=SimpleNamespace(db_table=QUALIFIED_TABLE, pk=SimpleNamespace(column="id"))
    )


def qualified_model(db_table):
    return SimpleNamespace(
        _meta=SimpleNamespace(db_table=db_table, pk=SimpleNamespace(column="id"))
    )


@pytest.mark.parametrize(
    "db_table",
    [
        QUALIFIED_TABLE,
        f'{SCHEMA}"."note',
        f'"{SCHEMA}"."note"',
    ],
)
def test_schema_qualified_db_table_probes(qualified_notes, db_table):
    model = qualified_model(db_table)
    principal = Principal(SimpleNamespace(pk=10), label="owner")

    assert check_preconditions(connection, model, pk=1) is None
    assert row_visible(model, 1, principal, connection=connection) is True
    assert visible_ids(model, principal, connection=connection) == [1]
    assert (
        write_allowed(
            model,
            "update",
            1,
            {"owner_id": 20},
            principal,
            connection=connection,
        )
        is True
    )


@pytest.fixture
def loud(db):
    ensure_roles(connection)
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL("CREATE TABLE {} (id integer PRIMARY KEY, body text)").format(
                sql.Identifier(LOUD)
            )
        )
        cursor.execute(
            sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(sql.Identifier(LOUD))
        )
        cursor.execute(
            sql.SQL("CREATE POLICY {} ON {} FOR SELECT USING (true)").format(
                sql.Identifier("rlsparity_loud_policy"), sql.Identifier(LOUD)
            )
        )
        cursor.execute(
            sql.SQL("GRANT SELECT ON {} TO {}, {}").format(
                sql.Identifier(LOUD), sql.Identifier(ENFORCED_ROLE), sql.Identifier(BYPASS_ROLE)
            )
        )
        cursor.execute(
            sql.SQL("INSERT INTO {} (id, body) VALUES (1, 'hello')").format(sql.Identifier(LOUD))
        )

    return SimpleNamespace(_meta=SimpleNamespace(db_table=LOUD, pk=SimpleNamespace(column="id")))


@pytest.mark.parametrize(
    ("db_table", "parts"),
    [
        ("note", ["note"]),
        ("schema.note", ["schema", "note"]),
        ('schema"."note', ["schema", "note"]),
        ('"schema"."note"', ["schema", "note"]),
        ("Loud", ["Loud"]),
    ],
)
def test_table_parts_and_quoted_table(db_table, parts):
    assert table_parts(db_table) == parts
    assert quoted_table(db_table) == ".".join(f'"{part}"' for part in parts)


def test_mixed_case_table_passes_preconditions(loud):
    assert check_preconditions(connection, loud, 1) is None


def test_mixed_case_write_grant_hint_is_quoted(loud):
    with pytest.raises(RoleMissingWriteGrant) as info:
        check_write_privilege(connection, loud, "update")

    assert f'GRANT UPDATE ON "{LOUD}" TO {ENFORCED_ROLE}' in str(info.value)


def test_mixed_case_owner_hint_is_quoted(loud):
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL("ALTER TABLE {} OWNER TO {}").format(
                sql.Identifier(LOUD), sql.Identifier(ENFORCED_ROLE)
            )
        )

    with pytest.raises(RoleOwnsTable) as info:
        check_preconditions(connection, loud, 1)

    assert f'ALTER TABLE "{LOUD}" OWNER TO' in str(info.value)


def test_mixed_case_rls_hint_is_quoted(loud):
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL("ALTER TABLE {} DISABLE ROW LEVEL SECURITY").format(sql.Identifier(LOUD))
        )

    with pytest.raises(RLSNotActive) as info:
        check_preconditions(connection, loud, 1)

    assert f'ALTER TABLE "{LOUD}" ENABLE ROW LEVEL SECURITY' in str(info.value)
