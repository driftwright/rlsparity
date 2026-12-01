"""Unit tests for the opt-in URL-conf candidate helper."""

import inspect
import subprocess
import sys
from types import SimpleNamespace

import pytest
from django.conf.urls.i18n import i18n_patterns
from django.test import override_settings
from django.urls import include, path, re_path
from django.views import View

import rlsparity
import rlsparity.plugin
from rlsparity.discover import discover_paths, unused_paths


def _view(request):
    raise AssertionError("discover_paths must not call a view")


class _ClassView(View):
    def dispatch(self, request, *args, **kwargs):
        raise AssertionError("discover_paths must not call a view")

    def get(self, request):
        raise AssertionError("discover_paths must not call a view")


_StubNote = type("Note", (), {})


class _StubModelView(View):
    model = _StubNote


class _StubQueryset:
    model = _StubNote


class _StubQuerysetView(View):
    queryset = _StubQueryset()


class _StubBaseQuerysetView(View):
    queryset = _StubQueryset()


class _StubInheritedQuerysetView(_StubBaseQuerysetView):
    pass


class _StubDjangoLikeMixin(View):
    model = None
    queryset = None


class _StubDjangoLikeView(_StubDjangoLikeMixin):
    queryset = _StubQueryset()


class _StubPlainView(View):
    pass


class _StubInvalidModelView(View):
    model = type("Note-2", (), {})


class _StubPropertyModelView(View):
    @property
    def model(self):
        raise AssertionError("property model must not be read")


class _StubPropertyQuerysetView(View):
    @property
    def queryset(self):
        raise AssertionError("property queryset must not be read")


class _StubTracingView(View):
    model = _StubNote

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        raise AssertionError("view must not be instantiated")

    def get_queryset(self):
        raise AssertionError("get_queryset must not be called")


def _notes():
    return [
        path("notes/", _view, name="note-list"),
        path("notes/<int:pk>/", _view, name="note-detail"),
    ]


# Used by the dotted module path test. No test client or database is involved.
urlpatterns = [path("ping/", _view, name="ping")]


@pytest.fixture(autouse=True)
def clear_plugin_state():
    rlsparity.plugin.FINDINGS.clear()
    rlsparity.plugin.ERRORS.clear()
    rlsparity.plugin.USED_NAMES.clear()
    yield
    rlsparity.plugin.FINDINGS.clear()
    rlsparity.plugin.ERRORS.clear()
    rlsparity.plugin.USED_NAMES.clear()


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


def _router_like():
    """The exact patterns a DRF SimpleRouter registers, built by hand."""
    return [
        re_path(r"^notes-leaky/$", _view, name="notes-leaky-list"),
        re_path(r"^notes-leaky/(?P<pk>[^/.]+)/$", _view, name="notes-leaky-detail"),
        re_path(r"^notes-correct/$", _view, name="notes-correct-list"),
        re_path(r"^notes-correct/(?P<pk>[^/.]+)/$", _view, name="notes-correct-detail"),
    ]


def test_router_like_re_paths_strip_anchors_and_show_named_groups():
    candidates = discover_paths([path("api/", include(_router_like()))])
    view = f"{_view.__module__}.{_view.__qualname__}"

    assert [(c.route, c.name, c.kind, c.view) for c in candidates] == [
        ("/api/notes-leaky/", "notes-leaky-list", "list", view),
        ("/api/notes-leaky/<pk>/", "notes-leaky-detail", "detail", view),
        ("/api/notes-correct/", "notes-correct-list", "list", view),
        ("/api/notes-correct/<pk>/", "notes-correct-detail", "detail", view),
    ]


def _default_router_like():
    """The patterns a DRF DefaultRouter registers, format suffixes included."""
    return [
        re_path(r"^$", _view, name="api-root"),
        re_path(r"^\.(?P<format>[a-z0-9]+)/?$", _view, name="api-root"),
        re_path(r"^notes-leaky/$", _view, name="notes-leaky-list"),
        re_path(
            r"^notes-leaky\.(?P<format>[a-z0-9]+)/?$",
            _view,
            name="notes-leaky-list",
        ),
        re_path(r"^notes-leaky/(?P<pk>[^/.]+)/$", _view, name="notes-leaky-detail"),
        re_path(
            r"^notes-leaky/(?P<pk>[^/.]+)\.(?P<format>[a-z0-9]+)/?$",
            _view,
            name="notes-leaky-detail",
        ),
        re_path(r"^notes-correct/$", _view, name="notes-correct-list"),
        re_path(
            r"^notes-correct\.(?P<format>[a-z0-9]+)/?$",
            _view,
            name="notes-correct-list",
        ),
        re_path(r"^notes-correct/(?P<pk>[^/.]+)/$", _view, name="notes-correct-detail"),
        re_path(
            r"^notes-correct/(?P<pk>[^/.]+)\.(?P<format>[a-z0-9]+)/?$",
            _view,
            name="notes-correct-detail",
        ),
    ]


def test_default_router_format_suffix_routes_are_shown_tidily():
    candidates = discover_paths([path("api/", include(_default_router_like()))])

    routes = [candidate.route for candidate in candidates]
    assert "/api/notes-leaky.<format>/" in routes
    assert "/api/notes-leaky/<pk>.<format>/" in routes
    assert not any("\\." in route or "/?" in route for route in routes)
    kinds = {(c.route, c.kind) for c in candidates}
    assert ("/api/notes-leaky.<format>/", "list") in kinds
    assert ("/api/notes-leaky/<pk>.<format>/", "detail") in kinds


def test_unused_paths_covers_format_suffixes_from_the_base_url():
    patterns = [path("api/", include(_default_router_like()))]
    used = ["/api/notes-leaky/", "/api/notes-leaky/16/", "/api/notes-leaky/16/?page=2"]

    assert [candidate.route for candidate in unused_paths(patterns, used)] == [
        "/api/",
        "/api/.<format>/",
        "/api/notes-correct/",
        "/api/notes-correct.<format>/",
        "/api/notes-correct/<pk>/",
        "/api/notes-correct/<pk>.<format>/",
    ]


def test_concrete_format_url_covers_only_the_format_list_candidate():
    patterns = [path("api/", include(_default_router_like()))]

    unused = [candidate.route for candidate in unused_paths(patterns, ["/api/notes-leaky.json/"])]
    assert "/api/notes-leaky.<format>/" not in unused
    assert "/api/notes-leaky/" in unused
    assert "/api/notes-leaky/<pk>/" in unused


def test_name_covers_both_list_candidates():
    patterns = [path("api/", include(_default_router_like()))]

    unused = [candidate.route for candidate in unused_paths(patterns, ["notes-leaky-list"])]
    assert "/api/notes-leaky/" not in unused
    assert "/api/notes-leaky.<format>/" not in unused


def test_allowed_format_group_displays_and_counts_as_the_base_url():
    patterns = [
        path(
            "api/",
            include(
                [
                    re_path(r"^notes-leaky/$", _view, name="notes-leaky-list"),
                    re_path(
                        r"^notes-leaky\.(?P<format>json|api)/?$",
                        _view,
                        name="notes-leaky-list",
                    ),
                ]
            ),
        )
    ]

    candidates = discover_paths(patterns)
    assert [candidate.route for candidate in candidates] == [
        "/api/notes-leaky/",
        "/api/notes-leaky.<format>/",
    ]
    assert unused_paths(patterns, ["/api/notes-leaky/"]) == ()


def _i18n_settings():
    return override_settings(
        USE_I18N=True,
        LANGUAGE_CODE="en",
        LANGUAGES=[("en", "English"), ("de", "German"), ("fr-ca", "French (Canada)")],
    )


def test_i18n_patterns_candidates_are_unprefixed():
    with _i18n_settings():
        patterns = i18n_patterns(*_notes())
        candidates = discover_paths(patterns)

    assert [candidate.route for candidate in candidates] == [
        "/notes/",
        "/notes/<int:pk>/",
    ]


def test_i18n_locale_prefixes_cover_unprefixed_candidates():
    with _i18n_settings():
        patterns = i18n_patterns(
            path("notes/", _view, name="note-list"),
            path("notes/<int:pk>/", _view, name="note-detail"),
            path("notes/other/", _view, name="note-other"),
        )

        assert [
            candidate.route
            for candidate in unused_paths(patterns, ["/en/notes/", "/de/notes/3/?page=2"])
        ] == ["/notes/other/"]
        assert [candidate.route for candidate in unused_paths(patterns, ["/fr-ca/notes/"])] == [
            "/notes/<int:pk>/",
            "/notes/other/",
        ]


def test_i18n_locale_prefix_keeps_format_suffix_rules():
    with _i18n_settings():
        patterns = i18n_patterns(
            re_path(r"^notes-leaky/$", _view, name="notes-leaky-list"),
            re_path(
                r"^notes-leaky\.(?P<format>[a-z0-9]+)/?$",
                _view,
                name="notes-leaky-list",
            ),
        )

        assert [candidate.route for candidate in unused_paths(patterns, ["/en/notes-leaky/"])] == []
        assert [
            candidate.route for candidate in unused_paths(patterns, ["/en/notes-leaky.json/"])
        ] == ["/notes-leaky/"]


def test_i18n_prefix_default_language_false_lists_and_matches_unprefixed():
    with _i18n_settings():
        patterns = i18n_patterns(*_notes(), prefix_default_language=False)

        assert [candidate.route for candidate in discover_paths(patterns)] == [
            "/notes/",
            "/notes/<int:pk>/",
        ]
        assert [candidate.route for candidate in unused_paths(patterns, ["/notes/"])] == [
            "/notes/<int:pk>/"
        ]
        assert [candidate.route for candidate in unused_paths(patterns, ["/de/notes/"])] == [
            "/notes/<int:pk>/"
        ]


def test_non_i18n_urlconf_does_not_strip_language_like_prefixes():
    with _i18n_settings():
        patterns = [path("notes/", _view, name="note-list")]

        assert [candidate.route for candidate in unused_paths(patterns, ["/en/notes/"])] == [
            "/notes/"
        ]


def test_mixed_urlconf_keeps_routes_outside_i18n_patterns_unprefixed():
    with _i18n_settings():
        patterns = [
            path("admin/", _view, name="admin:index"),
            path("admin-portal/", _view, name="portal:index"),
            *i18n_patterns(*_notes()),
        ]

        assert [candidate.route for candidate in discover_paths(patterns)] == [
            "/admin/",
            "/admin-portal/",
            "/notes/",
            "/notes/<int:pk>/",
        ]
        assert [candidate.route for candidate in unused_paths(patterns, ["/en/notes/"])] == [
            "/admin-portal/",
            "/notes/<int:pk>/",
        ]


def test_unused_paths_matches_router_like_concrete_urls():
    patterns = [path("api/", include(_router_like()))]
    used = ["/api/notes-leaky/", "/api/notes-leaky/16/", "/api/notes-leaky/16/?page=2"]

    assert [candidate.route for candidate in unused_paths(patterns, used)] == [
        "/api/notes-correct/",
        "/api/notes-correct/<pk>/",
    ]
    covered = [*used, "notes-correct-list"]
    assert [candidate.route for candidate in unused_paths(patterns, covered)] == [
        "/api/notes-correct/<pk>/"
    ]


def test_nameless_re_path_uses_path_shape_rules():
    candidates = discover_paths(
        [
            re_path(r"^notes/$", _view),
            re_path(r"^notes/(?P<pk>[^/.]+)/$", _view),
        ]
    )

    assert [(c.route, c.kind) for c in candidates] == [
        ("/notes/", "list"),
        ("/notes/<pk>/", "detail"),
    ]


def test_re_path_name_suffix_still_wins():
    candidates = discover_paths([re_path(r"^unusual/(?P<pk>[^/.]+)/$", _view, name="odd-list")])

    assert candidates[0].kind == "list"
    assert candidates[0].route == "/unusual/<pk>/"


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
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import rlsparity.plugin, sys; print('rlsparity.discover' in sys.modules)",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == "False"


def _unused_patterns():
    return [
        path("notes/", _view, name="notes:note-list"),
        path("notes/other/", _view, name="notes:other-list"),
        path("notes/<int:pk>/", _view, name="notes:note-detail"),
        path("notes/<int:pk>/edit/", _view, name="notes:edit"),
    ]


def test_unused_paths_matches_routes_names_and_query_strings():
    used = ["/notes/", "/notes/12/?page=2"]
    assert [c.route for c in unused_paths(_unused_patterns(), used)] == [
        "/notes/other/",
        "/notes/<int:pk>/edit/",
    ]
    names = unused_paths(_unused_patterns(), ["notes:other-list"])
    assert [c.route for c in names] == ["/notes/", "/notes/<int:pk>/", "/notes/<int:pk>/edit/"]


def test_unused_paths_applies_default_and_extra_ignores():
    patterns = [
        path("admin/", _view, name="admin:index"),
        path("static/<path:path>", _view, name="static"),
        path("internal/health/", _view, name="health"),
        path("notes/", _view, name="note-list"),
    ]
    assert [c.route for c in unused_paths(patterns, [], ignore=("/internal/",))] == ["/notes/"]


def test_path_converter_matches_one_or_more_segments():
    patterns = [path("files/<path:rest>/", _view, name="file")]

    assert [candidate.route for candidate in discover_paths(patterns)] == ["/files/<path:rest>/"]
    assert unused_paths(patterns, ["/files/a/b/c/"]) == ()
    assert unused_paths(patterns, ["/files/a/b/c/?download=1"]) == ()


def test_path_converter_does_not_widen_other_converters():
    patterns = [path("notes/<int:pk>/", _view, name="note-detail")]

    assert [candidate.route for candidate in unused_paths(patterns, ["/notes/1/2/"])] == [
        "/notes/<int:pk>/"
    ]
    assert unused_paths(patterns, ["/notes/3/"]) == ()


def test_path_converter_keeps_a_later_literal():
    patterns = [path("files/<path:rest>/edit/", _view, name="file-edit")]

    assert unused_paths(patterns, ["/files/a/b/edit/"]) == ()
    assert [candidate.route for candidate in unused_paths(patterns, ["/files/a/b/"])] == [
        "/files/<path:rest>/edit/"
    ]


def test_bare_path_converter_matches_one_segment_like_str():
    patterns = [path("files/<path>/", _view, name="file")]

    assert [candidate.route for candidate in unused_paths(patterns, ["/files/a/b/"])] == [
        "/files/<path>/"
    ]
    assert unused_paths(patterns, ["/files/a/"]) == ()


def test_path_converter_keeps_default_static_ignores():
    patterns = [path("static/<path:path>", _view, name="static")]

    assert unused_paths(patterns, []) == ()


def test_i18n_locale_prefix_covers_path_converter_candidates():
    with _i18n_settings():
        patterns = i18n_patterns(path("files/<path:rest>/", _view, name="file"))

        assert unused_paths(patterns, ["/en/files/a/b/c/"]) == ()


def _config(options=None, ini=None):
    opts, cfg = options or {}, ini or {}
    return SimpleNamespace(
        option=SimpleNamespace(verbose=0), getoption=opts.__getitem__, getini=cfg.__getitem__
    )


def _summary(config):
    lines = []
    reporter = SimpleNamespace(
        config=config,
        write_sep=lambda sep, title: lines.append(title),
        write_line=lines.append,
    )
    rlsparity.plugin.pytest_terminal_summary(reporter)
    return lines


def test_unused_report_is_silent_without_opt_in():
    assert _summary(_config()) == []
    rlsparity.plugin.FINDINGS.append(rlsparity.compare(True, True, url="/notes/"))
    assert not any("Unused URL-conf" in line for line in _summary(_config()))


def test_unused_report_lists_candidates_and_omits_used_ones():
    view = f"{_view.__module__}.{_view.__qualname__}"
    lines = _summary(_config({"--rlsparity-unused": _unused_patterns()}))
    assert "Unused URL-conf candidates (4):" in lines
    assert f"  list    /notes/other/           notes:other-list    {view}" in lines
    rlsparity.plugin.FINDINGS.append(rlsparity.compare(True, True, url="/notes/12/"))
    rlsparity.plugin.USED_NAMES.append("notes:other-list")
    text = "\n".join(_summary(_config({"--rlsparity-unused": _unused_patterns()})))
    assert "Unused URL-conf candidates (2):" in text
    assert "/notes/<int:pk>/edit/" in text
    assert "/notes/other/" not in text


def test_unused_report_shows_view_for_nameless_candidates():
    view = f"{_view.__module__}.{_view.__qualname__}"
    lines = _summary(_config({"--rlsparity-unused": [path("health/", _view)]}))
    assert f"  list    /health/   -   {view}" in lines


def test_unused_report_without_stubs_opt_in_has_no_stub_block():
    lines = _summary(_config({"--rlsparity-unused": _unused_patterns()}))
    assert "Unused URL-conf candidates (4):" in lines
    assert "Unused case stubs:" not in lines
    assert not any("Case(" in line for line in lines)


def test_stubs_without_unused_report_are_silent():
    assert _summary(_config({"--rlsparity-unused-stubs": True})) == []


def _stub_patterns():
    return [
        path("notes/", _view, name="notes:note-list"),
        path("notes/other/", _view, name="notes:other-list"),
        path("notes/<int:pk>/", _view, name="notes:note-detail"),
        path("notes/<int:pk>/edit/", _view, name="notes:edit"),
        path("health/", _view),
    ]


def test_unused_stubs_use_list_and_detail_shapes_with_placeholders():
    view = f"{_view.__module__}.{_view.__qualname__}"
    lines = _summary(
        _config({"--rlsparity-unused": _stub_patterns(), "--rlsparity-unused-stubs": True})
    )

    assert "Unused URL-conf candidates (5):" in lines
    assert "Unused case stubs:" in lines
    assert f"# list  notes:other-list  {view}" in lines
    assert f"# detail  notes:note-detail  {view}" in lines
    assert any(line.startswith(f"# other  notes:edit  {view}") for line in lines)
    assert f"# list  -  {view}" in lines
    assert '    url="/notes/other/",' in lines
    assert '    url="/notes/{pk}/",' in lines
    assert not any('url="/notes/<' in line for line in lines)
    assert "    principal=Principal(...)," in lines
    assert "    model=..." in lines
    assert "ListCase(" in lines
    assert "Case(" in lines
    assert "    ids=..." in lines
    assert "    pk=..." in lines


def _other_patterns():
    return [path("notes/<int:pk>/edit/", _view, name="notes:edit")]


def test_unused_stubs_render_other_candidates_as_write_cases():
    view = f"{_view.__module__}.{_view.__qualname__}"
    lines = _summary(
        _config(
            {
                "--rlsparity-unused": _other_patterns(),
                "--rlsparity-unused-stubs": True,
            }
        )
    )

    assert f"# other  notes:edit  {view}" in lines
    assert "WriteCase(" in lines
    assert '    url="/notes/{pk}/edit/",' in lines
    assert "    pk=...," in lines
    assert '    method="PATCH",' in lines
    assert "    values=...," in lines
    assert "    data=...," in lines
    assert "Case(" not in lines


def test_write_stub_without_placeholder_uses_post_and_no_pk():
    candidate = SimpleNamespace(
        kind="other",
        name="notes:import",
        route="/notes/import/",
        view="example.views.import_notes",
    )
    lines = rlsparity.plugin._stub_lines(candidate)

    assert "WriteCase(" in lines
    assert '    url="/notes/import/",' in lines
    assert "    pk=None," in lines
    assert '    method="POST",' in lines
    assert "    values=...," in lines
    assert "    data=...," in lines


def test_unused_stubs_fill_model_from_view_class():
    patterns = [
        path("notes/", _StubModelView.as_view(), name="notes:note-list"),
        path("notes/<int:pk>/", _StubModelView.as_view(), name="notes:note-detail"),
        path("queryset/", _StubQuerysetView.as_view(), name="notes:queryset-list"),
        path(
            "inherited/<int:pk>/",
            _StubInheritedQuerysetView.as_view(),
            name="notes:inherited-detail",
        ),
        path("django/", _StubDjangoLikeView.as_view(), name="notes:django-list"),
    ]
    lines = _summary(_config({"--rlsparity-unused": patterns, "--rlsparity-unused-stubs": True}))

    assert lines.count("    model=Note") == len(patterns)
    assert "    model=..." not in lines


def test_unused_stubs_fill_write_model_and_models_mapping():
    patterns = [
        path("notes/<int:pk>/edit/", _StubModelView.as_view(), name="notes:edit"),
        path(
            "notes/<int:pk>/archive/",
            _StubInheritedQuerysetView.as_view(),
            name="notes:archive",
        ),
        path("notes/<int:pk>/plain/", _StubPlainView.as_view(), name="notes:plain"),
    ]
    lines = _summary(_config({"--rlsparity-unused": patterns, "--rlsparity-unused-stubs": True}))

    assert lines.count("    model=Note,") == 2
    assert "    model=...," in lines
    assert "models={" in lines
    assert '    "notes:edit": Note,' in lines
    assert '    "notes:archive": Note,' in lines
    assert '"notes:plain": Note' not in lines
    assert lines.index("models={") < lines.index("writes={")


def test_unused_stubs_print_a_single_inferred_models_line_before_writes():
    patterns = [path("notes/<int:pk>/edit/", _StubModelView.as_view(), name="notes:edit")]
    lines = _summary(_config({"--rlsparity-unused": patterns, "--rlsparity-unused-stubs": True}))

    assert 'models={"notes:edit": Note}' in lines
    assert lines.index('models={"notes:edit": Note}') == lines.index("writes={") - 1


def test_unused_stubs_keep_placeholders_without_an_inferred_model():
    missing = SimpleNamespace(
        kind="other",
        name="notes:missing",
        route="/notes/<int:pk>/edit/",
        view="missing.views.Nope",
    )
    assert "    model=...," in rlsparity.plugin._stub_lines(missing)

    patterns = [
        path("function/", _view, name="function-list"),
        path("plain/", _StubPlainView.as_view(), name="plain-list"),
        path("invalid/", _StubInvalidModelView.as_view(), name="invalid-list"),
        path("model-property/", _StubPropertyModelView.as_view(), name="model-property-list"),
        path(
            "queryset-property/",
            _StubPropertyQuerysetView.as_view(),
            name="queryset-property-list",
        ),
        path("notes/<int:pk>/missing/", _view, name="notes:missing-edit"),
    ]
    lines = _summary(_config({"--rlsparity-unused": patterns, "--rlsparity-unused-stubs": True}))

    assert lines.count("    model=...") == 5
    assert "    model=...," in lines
    assert not any(line.startswith("models=") for line in lines)
    assert "# writes= mapping for cases_from_paths" in lines
    assert not any(line.startswith("models=") for line in rlsparity.plugin._writes_lines([missing]))


def test_unused_stub_model_inference_does_not_instantiate_or_run_the_view():
    candidate = SimpleNamespace(
        kind="list",
        name="notes:tracing-list",
        route="/tracing/",
        view=f"{__name__}.{_StubTracingView.__name__}",
    )
    assert "    model=Note" in rlsparity.plugin._stub_lines(candidate)

    other = SimpleNamespace(
        kind="other",
        name="notes:tracing-edit",
        route="/tracing/<int:pk>/edit/",
        view=f"{__name__}.{_StubTracingView.__name__}",
    )
    lines = rlsparity.plugin._writes_lines([other])
    assert 'models={"notes:tracing-edit": Note}' in lines


def test_unused_stubs_add_writes_mapping_for_other_candidates():
    patterns = [
        path("notes/<int:pk>/edit/", _view, name="notes:edit"),
        path("notes/<int:pk>/archive/", _view),
    ]
    lines = _summary(
        _config(
            {
                "--rlsparity-unused": patterns,
                "--rlsparity-unused-stubs": True,
            }
        )
    )

    assert "# writes= mapping for cases_from_paths" in lines
    assert "writes={" in lines
    assert '    "notes:edit": {"method": "PATCH", "values": ...},' in lines
    assert '    "/notes/<int:pk>/archive/": {"method": "PATCH", "values": ...},' in lines


def test_writes_mapping_uses_post_for_other_without_placeholder():
    candidate = SimpleNamespace(
        kind="other",
        name=None,
        route="/notes/import/",
        view="example.views.import_notes",
    )
    lines = rlsparity.plugin._writes_lines([candidate])

    assert "# writes= mapping for cases_from_paths" in lines
    assert '    "/notes/import/": {"method": "POST", "values": ...},' in lines


def test_unused_stubs_without_other_candidates_have_no_writes_mapping():
    lines = _summary(_config({"--rlsparity-unused": _notes(), "--rlsparity-unused-stubs": True}))

    assert "Unused case stubs:" in lines
    assert "ListCase(" in lines
    assert "Case(" in lines
    assert "WriteCase(" not in lines
    assert "# writes= mapping for cases_from_paths" not in lines
    assert not any(line.startswith("writes={") for line in lines)


def test_unused_stubs_with_no_candidates_have_no_stub_block():
    lines = _summary(
        _config(
            {
                "--rlsparity-unused": [path("notes/", _view, name="note-list")],
                "--rlsparity-unused-ignore": ["/notes/"],
                "--rlsparity-unused-stubs": True,
            }
        )
    )
    assert "Unused URL-conf candidates (0):" in lines
    assert "Unused case stubs:" not in lines
    assert not any("Case(" in line for line in lines)


def test_unused_stubs_ini_option_works_like_the_cli_flag():
    view = f"{_view.__module__}.{_view.__qualname__}"
    lines = _summary(
        _config(
            ini={
                "rlsparity_unused": _unused_patterns(),
                "rlsparity_unused_stubs": True,
            }
        )
    )
    assert "Unused URL-conf candidates (4):" in lines
    assert "Unused case stubs:" in lines
    assert f"# detail  notes:note-detail  {view}" in lines


def test_unused_report_ini_cli_and_ignores():
    lines = _summary(_config(ini={"rlsparity_unused": _unused_patterns()}))
    assert "Unused URL-conf candidates (4):" in lines
    cli = [path("cli-only/", _view, name="cli")]
    ini = [path("ini-only/", _view, name="ini")]
    text = "\n".join(_summary(_config({"--rlsparity-unused": cli}, {"rlsparity_unused": ini})))
    assert "/cli-only/" in text and "/ini-only/" not in text
    patterns = [path("one/", _view, name="one"), path("two/", _view, name="two")]
    config = _config(
        {"--rlsparity-unused": patterns, "--rlsparity-unused-ignore": ["/one/"]},
        {"rlsparity_unused_ignore": ["/two/"]},
    )
    assert "Unused URL-conf candidates (0):" in _summary(config)
