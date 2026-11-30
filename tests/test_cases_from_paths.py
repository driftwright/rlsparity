"""Tests for cases_from_paths, with no database."""

from django.urls import path

from rlsparity import Case, ListCase, Principal
from rlsparity.discover import PathCandidate, cases_from_paths

MODEL = type("Note", (), {})
ALICE = Principal(None, label="alice")
PATTERNS = [
    path("notes/", lambda request: None, name="notes:note-list"),
    path("notes/<int:pk>/", lambda request: None, name="notes:note-detail"),
]


def test_builds_list_then_detail_cases_in_principal_major_order():
    cases = cases_from_paths(
        PATTERNS,
        [ALICE, Principal(None, label="bob")],
        models={"notes:note-list": MODEL, "notes:note-detail": MODEL},
        pks=[1, 2],
        ids="results.*.id",
    )
    assert [type(c) for c in cases] == [ListCase, ListCase, Case, Case, Case, Case]
    assert [(c.principal.label, c.url) for c in cases[:2]] == [
        ("alice", "/notes/"),
        ("bob", "/notes/"),
    ]
    assert [c.ids for c in cases[:2]] == ["results.*.id"] * 2
    expected = [(p, pk, f"/notes/{pk}/") for p in ("alice", "bob") for pk in (1, 2)]
    assert [(c.principal.label, c.pk, c.url) for c in cases[2:]] == expected
    assert all(c.model is MODEL for c in cases)


def test_lookup_mappings_skips_and_shapes():
    candidates = [
        PathCandidate("/l/", "list", "list", "v"),
        PathCandidate("/o/", "other-list", "list", "v"),
        PathCandidate("/<int:pk>/", "detail", "detail", "v"),
        PathCandidate("/<int:pk>/e/", "edit-detail", "detail", "v"),
    ]
    cases = cases_from_paths(
        candidates,
        [ALICE],
        models=dict.fromkeys((c.name for c in candidates), MODEL),
        pks={"detail": [3, 4]},
        ids={"list": "id"},
    )
    assert [(type(c), c.url) for c in cases] == [(ListCase, "/l/"), (Case, "/3/"), (Case, "/4/")]

    route = PathCandidate("/n/", "n", "list", "v")
    view = PathCandidate("/n/", "n", "list", "v")
    assert cases_from_paths([route], [ALICE], models={"/n/": MODEL}, ids="id")[0].model is MODEL
    assert cases_from_paths([view], [ALICE], models={"v": MODEL}, ids="id")[0].model is MODEL
    slug = PathCandidate("/n/<slug:s>/<int:pk>/", "detail", "detail", "v")
    assert cases_from_paths([slug], [ALICE], models={"detail": MODEL}, pks=[1]) == []
    concrete = PathCandidate("/n/current/", "c", "detail", "v")
    concrete_cases = cases_from_paths([concrete], [ALICE], models={"c": MODEL}, pks=[7, 8])
    assert [(c.url, c.pk) for c in concrete_cases] == [("/n/current/", 7), ("/n/current/", 8)]

    ignored = [
        PathCandidate("/l/", "list", "list", "v"),
        PathCandidate("/n/<int:pk>/c/", "comments", "other", "v"),
        PathCandidate("/n.<format>/", "format-list", "list", "v"),
        PathCandidate("/admin/", "admin:index", "list", "v"),
        PathCandidate("/static/<path:p>", "static", "list", "v"),
        PathCandidate("/i/health/", "health", "list", "v"),
        PathCandidate("/n/<int:pk>/", "unmapped", "detail", "v"),
    ]
    mapped = dict.fromkeys((c.name for c in ignored if c.name != "unmapped"), MODEL)
    rest = cases_from_paths(ignored, [ALICE], models=mapped, ids="id", ignore=("/i/",))
    assert [c.url for c in rest] == ["/l/"]

    candidate = PathCandidate("/notes/<int:pk>/", "notes:note-detail", "detail", "v")
    cases = cases_from_paths([candidate], [ALICE], models={"notes:note-detail": MODEL}, pks=[5])
    assert [(c.url, c.pk) for c in cases] == [("/notes/5/", 5)]
    assert cases_from_paths([], [ALICE], models={"notes:note-detail": MODEL}, pks=[5]) == []
    assert cases_from_paths(PATTERNS, [], models={"notes:note-list": MODEL}, ids="id") == []
    assert cases_from_paths(PATTERNS, [ALICE], models={}, ids="id") == []
    calls = []

    def tracing_view(request):
        calls.append(request)

    cases_from_paths([path("t/", tracing_view, name="t")], [ALICE], models={"t": MODEL}, ids="id")
    assert calls == []
