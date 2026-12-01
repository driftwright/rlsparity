"""Tests for cases_from_paths, with no database."""

from django.urls import path

from rlsparity import Case, ListCase, Principal, WriteCase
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


def test_writes_are_opt_in_and_insert_follows_list_case():
    models = {"notes:note-list": MODEL, "notes:note-detail": MODEL}
    without = cases_from_paths(PATTERNS, [ALICE], models=models, pks=[1], ids="id")
    empty = cases_from_paths(PATTERNS, [ALICE], models=models, pks=[1], ids="id", writes={})
    assert [type(c) for c in without] == [ListCase, Case]
    assert [(type(c), c.url) for c in empty] == [(type(c), c.url) for c in without]

    cases = cases_from_paths(
        PATTERNS,
        [ALICE, Principal(None, label="bob")],
        models={"notes:note-list": MODEL},
        ids="results.*.id",
        writes={"notes:note-list": {"values": {"title": "x"}, "data": {"title": "x"}}},
    )
    assert [type(c) for c in cases] == [ListCase, ListCase, WriteCase, WriteCase]
    writes = cases[2:]
    assert [w.principal.label for w in writes] == ["alice", "bob"]
    expected = ("/notes/", None, "POST", {"title": "x"}, {"title": "x"}, None)
    assert all((w.url, w.pk, w.method, w.values, w.data, w.operation) == expected for w in writes)


def test_detail_writes_for_patch_and_delete_reuse_detail_urls_and_pks():
    candidate = PathCandidate("/notes/<int:pk>/", "notes:note-detail", "detail", "v")
    cases = cases_from_paths(
        [candidate],
        [ALICE],
        models={"notes:note-detail": MODEL},
        pks=[1, 2],
        writes={
            "notes:note-detail": [
                {"method": "PATCH", "values": {"title": "x"}},
                {"method": "DELETE"},
            ]
        },
    )
    assert [type(c) for c in cases] == [Case, Case] + [WriteCase] * 4
    assert [(c.url, c.pk) for c in cases[:2]] == [("/notes/1/", 1), ("/notes/2/", 2)]
    patches, deletes = cases[2:4], cases[4:]
    assert [(w.url, w.pk) for w in patches] == [("/notes/1/", 1), ("/notes/2/", 2)]
    assert all(w.method == "PATCH" and w.values == {"title": "x"} for w in patches)
    assert [(w.url, w.pk) for w in deletes] == [("/notes/1/", 1), ("/notes/2/", 2)]
    assert all(w.method == "DELETE" and w.values is None for w in deletes)
    assert all(w.operation is None for w in cases[2:])


def test_other_route_becomes_write_case_only():
    candidate = PathCandidate("/notes/<int:pk>/update/", "notes:note-update", "other", "v")
    assert (
        cases_from_paths([candidate], [ALICE], models={"notes:note-update": MODEL}, pks=[3]) == []
    )
    cases = cases_from_paths(
        [candidate],
        [ALICE],
        models={"notes:note-update": MODEL},
        pks=[3],
        writes={"notes:note-update": {"method": "PATCH", "values": {"title": "x"}}},
    )
    assert [type(c) for c in cases] == [WriteCase]
    assert (cases[0].url, cases[0].pk) == ("/notes/3/update/", 3)


def test_writes_skip_incomplete_candidates_without_requesting_the_view():
    calls = []

    def tracing_view(request):
        calls.append(request)

    candidates = [
        PathCandidate("/notes/", "insert", "list", "tracing"),
        PathCandidate("/notes/<int:pk>/", "detail", "detail", "tracing"),
        PathCandidate("/notes/<int:pk>/<slug:s>/", "extra", "other", "tracing"),
        PathCandidate("/notes.<format>/", "format", "list", "tracing"),
        PathCandidate("/admin/notes/", "admin:notes", "list", "tracing"),
        PathCandidate("/static/notes/", "static", "list", "tracing"),
        PathCandidate("/i/notes/", "custom", "list", "tracing"),
    ]
    detail = candidates[1]
    value = {"values": {"title": "x"}}
    writes = dict.fromkeys(("extra", "format", "admin:notes", "static", "custom"), value)
    writes |= {"insert": {}, "detail": {"method": "PATCH"}}
    cases = cases_from_paths(
        candidates,
        [ALICE],
        models=dict.fromkeys((c.name for c in candidates), MODEL),
        pks=[1],
        writes=writes,
        ignore=("/i/",),
    )
    assert [type(c) for c in cases] == [Case]
    assert calls == []
    assert (
        cases_from_paths(
            [detail], [ALICE], models={"detail": MODEL}, writes={"detail": {"method": "DELETE"}}
        )
        == []
    )

    n = PathCandidate("/n/", "n", "list", "v")
    writes = {"values": {"title": "x"}}
    by_route = cases_from_paths([n], [ALICE], models={"n": MODEL}, writes={"/n/": writes})
    by_view = cases_from_paths([n], [ALICE], models={"n": MODEL}, writes={"v": writes})
    assert [type(c) for c in by_route] == [type(c) for c in by_view] == [WriteCase]
    assert by_route == by_view
