"""Unit tests for the opt-in URL-conf candidate helper."""

import inspect

from django.urls import include, path
from django.views import View

import rlsparity
import rlsparity.plugin
from rlsparity.discover import discover_paths


def _view(request):
    raise AssertionError("discover_paths must not call a view")


class _ClassView(View):
    def dispatch(self, request, *args, **kwargs):
        raise AssertionError("discover_paths must not call a view")

    def get(self, request):
        raise AssertionError("discover_paths must not call a view")


def _notes():
    return [
        path("notes/", _view, name="note-list"),
        path("notes/<int:pk>/", _view, name="note-detail"),
    ]


# Used by the dotted module path test. No test client or database is involved.
urlpatterns = [path("ping/", _view, name="ping")]


def test_list_and_detail_routes_keep_converters():
    candidates = discover_paths(_notes())

    assert [(candidate.route, candidate.name, candidate.kind) for candidate in candidates] == [
        ("/notes/", "note-list", "list"),
        ("/notes/<int:pk>/", "note-detail", "detail"),
    ]


def test_function_view_reports_its_dotted_path():
    candidates = discover_paths([path("notes/", _view, name="note-list")])

    assert candidates[0].view == f"{_view.__module__}.{_view.__qualname__}"


def test_include_keeps_the_view_dotted_path():
    plain = discover_paths([path("notes/", _view, name="note-list")])
    included = discover_paths([path("api/", include([path("notes/", _view, name="note-list")]))])

    assert included[0].route != plain[0].route
    assert included[0].view == plain[0].view == f"{_view.__module__}.{_view.__qualname__}"


def test_class_based_view_reports_the_class():
    candidates = discover_paths([path("notes/<int:pk>/", _ClassView.as_view(), name="detail")])

    assert candidates[0].view == f"{_ClassView.__module__}.{_ClassView.__qualname__}"
    assert not candidates[0].view.endswith(".as_view")


def test_nested_includes_join_every_prefix():
    api_patterns = [
        *_notes(),
        path("v2/", include(_notes())),
    ]

    candidates = discover_paths([path("api/", include(api_patterns))])

    assert [candidate.route for candidate in candidates] == [
        "/api/notes/",
        "/api/notes/<int:pk>/",
        "/api/v2/notes/",
        "/api/v2/notes/<int:pk>/",
    ]


def test_namespaced_include_joins_names():
    candidates = discover_paths([path("api/", include((_notes(), "notes"), namespace="api"))])

    assert [candidate.name for candidate in candidates] == [
        "api:note-list",
        "api:note-detail",
    ]


def test_unnamed_pattern_has_no_name():
    candidates = discover_paths([path("health/", _view)])

    assert candidates[0].name is None
    assert candidates[0].kind == "list"


def test_name_suffixes_win_over_route_shape():
    candidates = discover_paths(
        [
            path("unusual/<int:pk>/", _view, name="odd-list"),
            path("plain/", _view, name="odd_detail"),
        ]
    )

    assert [candidate.kind for candidate in candidates] == ["list", "detail"]


def test_nested_resource_is_other():
    candidates = discover_paths([path("notes/<int:pk>/comments/", _view, name="note-comments")])

    assert candidates[0].kind == "other"


def test_included_nested_resource_is_other():
    candidates = discover_paths(
        [path("notes/<int:pk>/", include([path("comments/", _view, name="note-comments")]))]
    )

    assert candidates[0].route == "/notes/<int:pk>/comments/"
    assert candidates[0].kind == "other"


def test_dotted_module_path_is_accepted():
    candidates = discover_paths(__name__)

    assert [candidate.route for candidate in candidates] == ["/ping/"]


def test_views_are_not_called():
    calls = []

    def tracing_view(request):
        calls.append(request)
        raise AssertionError("discover_paths must not call a view")

    discover_paths([path("traced/", tracing_view, name="traced")])

    assert calls == []


def test_discover_is_not_imported_by_the_plugin_or_package():
    assert "discover" not in inspect.getsource(rlsparity)
    assert "discover" not in inspect.getsource(rlsparity.plugin)
