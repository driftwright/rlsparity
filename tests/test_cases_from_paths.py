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

OTHER_MODEL = type("Other", (), {})


class ModelView:
    model = MODEL


class OtherModelView:
    model = OTHER_MODEL


class QuerysetModel:
    model = MODEL


class QuerysetView:
    queryset = QuerysetModel()


class BaseQuerysetView:
    queryset = QuerysetModel()


class InheritedQuerysetView(BaseQuerysetView):
    pass


class DjangoLikeMixin:
    model = None
    queryset = None


class DjangoLikeView(DjangoLikeMixin):
    queryset = QuerysetModel()


class PlainView:
    pass


class PropertyModelView:
    @property
    def model(self):
        raise AssertionError("property model must not be read")


class PropertyQuerysetView:
    @property
    def queryset(self):
        raise AssertionError("property queryset must not be read")


class QuerysetWithoutModelView:
    queryset = object()


class TracingView:
    model = MODEL

    def __init__(self):
        raise AssertionError("view must not be instantiated")

    def get_queryset(self):
        raise AssertionError("get_queryset must not be called")


def tracing_function(request):
    raise AssertionError("function view must not run")


def view_path(name):
    return f"{__name__}.{name}"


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


def test_incomplete_reads_are_reported(capsys):
    candidates = [
        PathCandidate("/notes/", "notes:note-list", "list", "v"),
        PathCandidate("/notes/<int:pk>/", "notes:note-detail", "detail", "v"),
    ]
    models = {"notes:note-list": MODEL, "notes:note-detail": MODEL}
    skipped = []
    assert cases_from_paths(candidates, [ALICE], models=models, skipped=skipped) == []
    assert skipped == [
        "notes:note-list: list needs ids",
        "notes:note-detail: detail needs pks",
    ]

    skipped = []
    assert (
        cases_from_paths(
            candidates[:1], [ALICE], models=models, ids={"other": "id"}, skipped=skipped
        )
        == []
    )
    assert skipped == ["notes:note-list: list needs ids"]

    assert cases_from_paths(candidates, [ALICE], models=models) == []
    assert capsys.readouterr().out == ""


def test_unformattable_routes_are_reported():
    candidate = PathCandidate("/notes/<int:pk>/<slug:s>/", "notes:note-detail", "detail", "v")
    skipped = []
    assert (
        cases_from_paths(
            [candidate], [ALICE], models={"notes:note-detail": MODEL}, pks=[1], skipped=skipped
        )
        == []
    )
    assert skipped == ["notes:note-detail: detail route could not be formatted"]

    skipped = []
    cases = cases_from_paths(
        [candidate],
        [ALICE],
        models={"notes:note-detail": MODEL},
        pks=[1],
        writes={"notes:note-detail": {"method": "PATCH", "values": {"title": "x"}}},
        skipped=skipped,
    )
    assert cases == []
    assert skipped == [
        "notes:note-detail: detail route could not be formatted",
        "notes:note-detail: write route could not be formatted",
    ]


def test_incomplete_writes_are_reported_without_hiding_complete_ones():
    candidates = [
        PathCandidate("/notes/new/", "insert", "other", "v"),
        PathCandidate("/notes/<int:pk>/edit/", "update", "other", "v"),
        PathCandidate("/notes/<int:pk>/update/", "update-ok", "other", "v"),
    ]
    models = dict.fromkeys((c.name for c in candidates), MODEL)
    skipped = []
    cases = cases_from_paths(
        candidates,
        [ALICE],
        models=models,
        pks=[2],
        writes={
            "insert": {},
            "update": {"method": "PATCH"},
            "update-ok": {"method": "PATCH", "values": {"title": "x"}},
        },
        skipped=skipped,
    )
    assert [(type(c), c.url, c.pk) for c in cases] == [(WriteCase, "/notes/2/update/", 2)]
    assert skipped == ["insert: write needs values", "update: write needs values"]

    skipped = []
    assert (
        cases_from_paths(
            [candidates[1]],
            [ALICE],
            models=models,
            writes={"update": {"method": "PATCH", "values": {"title": "x"}}},
            skipped=skipped,
        )
        == []
    )
    assert skipped == ["update: write needs pks"]

    skipped = []
    placeholder = PathCandidate("/notes/<int:pk>/new/", "insert-ph", "other", "v")
    assert (
        cases_from_paths(
            [placeholder],
            [ALICE],
            models={"insert-ph": MODEL},
            pks=[1],
            writes={"insert-ph": {"values": {"title": "x"}}},
            skipped=skipped,
        )
        == []
    )
    assert skipped == ["insert-ph: write route could not be formatted"]


def test_complete_run_leaves_skipped_empty():
    skipped = []
    cases = cases_from_paths(
        PATTERNS,
        [ALICE],
        models={"notes:note-list": MODEL, "notes:note-detail": MODEL},
        pks=[1],
        ids="id",
        writes={"notes:note-list": {"values": {"title": "x"}}},
        skipped=skipped,
    )
    assert [type(c) for c in cases] == [ListCase, WriteCase, Case]
    assert skipped == []

    candidates = [
        PathCandidate("/notes/", "notes:note-list", "list", view_path("ModelView")),
        PathCandidate("/notes/<int:pk>/", "notes:note-detail", "detail", view_path("ModelView")),
    ]
    skipped = []
    inferred = cases_from_paths(
        candidates, [ALICE], infer_models=True, ids="id", pks=[1], skipped=skipped
    )
    assert [type(c) for c in inferred] == [ListCase, Case]
    assert skipped == []


def test_ignored_and_unmapped_candidates_are_not_reported():
    candidates = [
        PathCandidate("/notes.<format>/", "format", "list", "v"),
        PathCandidate("/admin/notes/", "admin:notes", "list", "v"),
        PathCandidate("/notes/<int:pk>/", "unmapped", "detail", "v"),
        PathCandidate("/notes/<int:pk>/comments/", "comments", "other", "v"),
    ]
    skipped = []
    cases = cases_from_paths(
        candidates,
        [ALICE],
        models={"format": MODEL, "admin:notes": MODEL, "comments": MODEL},
        ids="id",
        skipped=skipped,
    )
    assert cases == []
    assert skipped == []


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


def test_next_url_defaults_to_none_on_every_list_case():
    kwargs = {
        "models": {"notes:note-list": MODEL, "notes:note-detail": MODEL},
        "pks": [1],
        "ids": "id",
        "writes": {"notes:note-list": {"values": {"title": "x"}}},
    }
    omitted = cases_from_paths(PATTERNS, [ALICE], **kwargs)
    explicit = cases_from_paths(PATTERNS, [ALICE], next_url=None, **kwargs)
    assert [type(c) for c in omitted] == [ListCase, WriteCase, Case]
    assert omitted == explicit
    assert [c.next_url for c in omitted if isinstance(c, ListCase)] == [None]


def test_next_url_is_attached_to_every_list_case_only():
    def next_url(*args, **kwargs):
        raise AssertionError("next_url must not be called while building cases")

    cases = cases_from_paths(
        PATTERNS,
        [ALICE, Principal(None, label="bob")],
        models={"notes:note-list": MODEL, "notes:note-detail": MODEL},
        pks=[1],
        ids="id",
        writes={"notes:note-list": {"values": {"title": "x"}}},
        next_url=next_url,
    )
    assert [type(c) for c in cases] == [ListCase, ListCase, WriteCase, WriteCase, Case, Case]
    assert [c.next_url for c in cases if isinstance(c, ListCase)] == [next_url, next_url]
    assert not any(hasattr(c, "next_url") for c in cases if not isinstance(c, ListCase))


def test_infer_models_is_opt_in():
    candidates = [
        PathCandidate("/notes/", "notes:note-list", "list", view_path("ModelView")),
        PathCandidate("/notes/<int:pk>/", "notes:note-detail", "detail", view_path("ModelView")),
    ]
    assert cases_from_paths(candidates, [ALICE], ids="id", pks=[1]) == []
    assert cases_from_paths(candidates, [ALICE], models={}, ids="id", pks=[1]) == []
    skipped = []
    cases_from_paths(candidates, [ALICE], models={}, skipped=skipped)
    assert skipped == []


def test_infer_models_from_model_attribute_matches_explicit_mapping():
    candidates = [
        PathCandidate("/notes/", "notes:note-list", "list", view_path("ModelView")),
        PathCandidate("/notes/<int:pk>/", "notes:note-detail", "detail", view_path("ModelView")),
    ]
    inferred = cases_from_paths(candidates, [ALICE], infer_models=True, pks=[1], ids="id")
    mapped = cases_from_paths(
        candidates,
        [ALICE],
        models={"notes:note-list": MODEL, "notes:note-detail": MODEL},
        pks=[1],
        ids="id",
    )
    assert inferred == mapped
    assert [type(c) for c in inferred] == [ListCase, Case]
    assert cases_from_paths(candidates, [], infer_models=True, pks=[1], ids="id") == []


def test_infer_models_from_queryset_including_inherited():
    candidates = [
        PathCandidate("/a/", "a-list", "list", view_path("QuerysetView")),
        PathCandidate("/b/", "b-list", "list", view_path("InheritedQuerysetView")),
    ]
    cases = cases_from_paths(candidates, [ALICE], infer_models=True, ids="id")
    assert [type(c) for c in cases] == [ListCase, ListCase]
    assert [c.model for c in cases] == [MODEL, MODEL]

    django_like = PathCandidate("/d/", "d-list", "list", view_path("DjangoLikeView"))
    inherited_none = cases_from_paths([django_like], [ALICE], infer_models=True, ids="id")
    assert [c.model for c in inherited_none] == [MODEL]
    skipped = []
    assert (
        cases_from_paths(
            [PathCandidate("/n/", "n-list", "list", view_path("DjangoLikeMixin"))],
            [ALICE],
            infer_models=True,
            ids="id",
            skipped=skipped,
        )
        == []
    )
    assert skipped == [f"n-list: view {view_path('DjangoLikeMixin')} has no model or queryset"]


def test_explicit_model_mapping_wins_over_view():
    candidate = PathCandidate("/notes/", "notes:note-list", "list", view_path("OtherModelView"))
    cases = cases_from_paths(
        [candidate], [ALICE], models={"notes:note-list": MODEL}, infer_models=True, ids="id"
    )
    assert [c.model for c in cases] == [MODEL]


def test_infer_models_skip_reasons():
    missing = view_path("MissingView")
    function_view = view_path("tracing_function")
    candidates = [
        PathCandidate("/missing/", "notes:missing", "list", missing),
        PathCandidate("/fn/", "notes:fn-list", "list", function_view),
        PathCandidate("/notes/", None, "list", view_path("PlainView")),
        PathCandidate("/qs/", "notes:qs-list", "list", view_path("QuerysetWithoutModelView")),
        PathCandidate("/pm/", "notes:pm-list", "list", view_path("PropertyModelView")),
        PathCandidate("/pq/", "notes:pq-list", "list", view_path("PropertyQuerysetView")),
        PathCandidate("/tm/", "notes:tm-list", "list", view_path("TracingView")),
    ]
    skipped = []
    cases = cases_from_paths(candidates, [ALICE], infer_models=True, ids="id", skipped=skipped)
    assert [c.model for c in cases] == [MODEL]
    assert skipped == [
        f"notes:missing: could not import view {missing}",
        f"notes:fn-list: view {function_view} is not a class",
        f"/notes/: view {view_path('PlainView')} has no model or queryset",
        f"notes:qs-list: queryset on {view_path('QuerysetWithoutModelView')} has no model",
        f"notes:pm-list: view {view_path('PropertyModelView')} has no model or queryset",
        f"notes:pq-list: view {view_path('PropertyQuerysetView')} has no model or queryset",
    ]


def test_infer_models_without_skipped_list_is_silent(capsys):
    candidate = PathCandidate("/notes/", "notes:note-list", "list", view_path("ModelView"))
    cases = cases_from_paths([candidate], [ALICE], infer_models=True, ids="id")
    assert [c.model for c in cases] == [MODEL]
    assert capsys.readouterr().out == ""


def test_infer_models_does_not_instantiate_or_run_the_view():
    candidate = PathCandidate("/t/", "t-list", "list", view_path("TracingView"))
    cases = cases_from_paths([candidate], [ALICE], infer_models=True, ids="id")
    assert [c.model for c in cases] == [MODEL]

    function_view = view_path("tracing_function")
    skipped = []
    function_case = PathCandidate("/f/", "f-list", "list", function_view)
    assert (
        cases_from_paths([function_case], [ALICE], infer_models=True, ids="id", skipped=skipped)
        == []
    )
    assert skipped == [f"f-list: view {function_view} is not a class"]
