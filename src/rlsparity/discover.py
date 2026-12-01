"""List candidates from a Django URL conf for hand-written parity cases.

Import this from your tests. It only inspects a Django URL conf; it does not
request URLs and does not register cases. ``cases_from_paths`` builds
``Case`` / ``ListCase`` objects from a mapping the caller supplies, and
``WriteCase`` objects when a ``writes`` mapping is also supplied.
"""

import inspect
import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from django.conf import settings
from django.urls import get_resolver
from django.urls.resolvers import (
    LocalePrefixPattern,
    RegexPattern,
    URLPattern,
    URLResolver,
)

if TYPE_CHECKING:
    from rlsparity import Case, ListCase, Principal, WriteCase

_LIST_SUFFIXES = ("-list", "_list")
_DETAIL_SUFFIXES = ("-detail", "_detail")
_CONVERTER = re.compile(r"<[^>]+>")
_NAMED_GROUP = re.compile(r"\(\?P<([^>]+)>[^)]*\)")
_FORMAT_SUFFIX = re.compile(r"\\\.<format>")
_OPTIONAL_SLASH = re.compile(r"/\?(?=\$|$)")

DEFAULT_UNUSED_IGNORES: tuple[str, ...] = (
    "/admin/",
    "/static/",
    "admin:",
    "django.contrib.admin.",
    "django.contrib.staticfiles.",
    "django.views.static.",
)


@dataclass(frozen=True)
class PathCandidate:
    """One URL pattern found in a URL conf.

    ``route`` keeps converters such as ``<int:pk>``. ``view`` is the dotted path
    of the callback, with a class-based view reported as its class. ``kind`` is a
    rough hint, not an inferred model, method or concrete object URL.
    """

    route: str
    name: str | None
    kind: str
    view: str


def discover_paths(urlconf: Any) -> tuple[PathCandidate, ...]:
    """Return URL patterns from ``urlconf`` without requesting any URL.

    ``urlconf`` is a dotted path, a module or a list/tuple of urlpatterns.
    Patterns are returned in declaration order, walking includes recursively.
    """
    return tuple(_walk(_resolver(urlconf), "", ()))


def unused_paths(
    urlconf: Any, used: Iterable[str], *, ignore: Iterable[str] = ()
) -> tuple[PathCandidate, ...]:
    """Return candidates whose route or name was not used.

    Query strings are stripped, ordinary converters match one path segment,
    ``<path:...>`` converters match one or more, and ``ignore`` prefixes extend
    :data:`DEFAULT_UNUSED_IGNORES`.
    """
    resolver = _resolver(urlconf)
    prefixes = DEFAULT_UNUSED_IGNORES + tuple(ignore)
    values = [value for value in used if isinstance(value, str)]
    stripped = [value.split("?", 1)[0] for value in values]
    languages = _locale_prefixes(resolver)
    if languages:
        stripped = _with_locale_remainders(stripped, languages)
    names = set(values)
    return tuple(
        candidate
        for candidate in _walk(resolver, "", ())
        if not _ignored(candidate, prefixes) and not _used(candidate, stripped, names)
    )


def _resolver(urlconf: Any) -> URLResolver:
    if isinstance(urlconf, (list, tuple)):
        return URLResolver(RegexPattern(r"^/"), urlconf)
    return get_resolver(urlconf)


def _locale_prefixes(resolver: URLResolver) -> tuple[str, ...]:
    if not _has_locale_prefix(resolver):
        return ()
    codes = [code for code, _ in settings.LANGUAGES]
    return tuple(sorted(codes, key=len, reverse=True))


def _has_locale_prefix(resolver: URLResolver) -> bool:
    for entry in resolver.url_patterns:
        if isinstance(entry.pattern, LocalePrefixPattern):
            return True
        if isinstance(entry, URLResolver) and _has_locale_prefix(entry):
            return True
    return False


def _with_locale_remainders(urls: list[str], languages: tuple[str, ...]) -> list[str]:
    remainders = []
    for url in urls:
        for code in languages:
            prefix = f"/{code}/"
            if url.startswith(prefix):
                remainders.append(_normalise_route(url[len(prefix) :]))
                break
    return urls + remainders


def _ignored(candidate: PathCandidate, prefixes: tuple[str, ...]) -> bool:
    fields = (candidate.route, candidate.name or "", candidate.view)
    return any(field.startswith(prefix) for prefix in prefixes for field in fields)


def _used(candidate: PathCandidate, urls: list[str], names: set[str]) -> bool:
    if candidate.name is not None and candidate.name in names:
        return True
    if _route_used(candidate.route, urls):
        return True
    base = _format_suffix_base(candidate.route)
    return base is not None and _route_used(base, urls)


def _route_used(route: str, urls: list[str]) -> bool:
    pattern = _route_matcher(route)
    return any(url == route or pattern.fullmatch(url) for url in urls)


def _format_suffix_base(route: str) -> str | None:
    suffix = ".<format>/"
    if route.endswith(suffix):
        return _normalise_route(route[: -len(suffix)] + "/")
    return None


def _route_matcher(route: str) -> re.Pattern[str]:
    parts = []
    cursor = 0
    for match in _CONVERTER.finditer(route):
        parts.append(re.escape(route[cursor : match.start()]))
        parts.append(".+" if _is_path_converter(match.group()) else "[^/]+")
        cursor = match.end()
    parts.append(re.escape(route[cursor:]))
    return re.compile("".join(parts))


def _is_path_converter(token: str) -> bool:
    converter, colon, _ = token[1:-1].partition(":")
    return bool(colon) and converter == "path"


def _walk(
    resolver: URLResolver, prefix: str, namespaces: tuple[str, ...]
) -> Iterator[PathCandidate]:
    for entry in resolver.url_patterns:
        if isinstance(entry, URLResolver):
            namespace = entry.namespace
            child_namespaces = namespaces + (namespace,) if namespace else namespaces
            if isinstance(entry.pattern, LocalePrefixPattern):
                child_prefix = prefix
            else:
                child_prefix = prefix + _normalise_piece(str(entry.pattern))
            yield from _walk(entry, child_prefix, child_namespaces)
        elif isinstance(entry, URLPattern):
            route = _normalise_route(prefix + _normalise_piece(str(entry.pattern)))
            name = _join_name(namespaces, entry.name)
            yield PathCandidate(
                route=route,
                name=name,
                kind=_classify(route, name),
                view=entry.lookup_str,
            )


def _normalise_piece(pattern: str) -> str:
    """Rewrite DRF-style named groups and drop the anchors Django adds."""
    pattern = _NAMED_GROUP.sub(r"<\1>", pattern)
    if _FORMAT_SUFFIX.search(pattern):
        pattern = _FORMAT_SUFFIX.sub(".<format>", pattern)
        pattern = _OPTIONAL_SLASH.sub("/", pattern)
    pattern = pattern.removeprefix("^")
    pattern = pattern.removesuffix("$")
    return pattern


def _normalise_route(route: str) -> str:
    route = "/" + route.lstrip("/")
    while "//" in route:
        route = route.replace("//", "/")
    return route


def _join_name(namespaces: tuple[str, ...], name: str | None) -> str | None:
    if name is None:
        return None
    return ":".join((*namespaces, name))


def _classify(route: str, name: str | None) -> str:
    """Apply the documented name-suffix and path-shape rules, in order."""
    suffix = name.rsplit(":", 1)[-1] if name else ""
    if suffix.endswith(_LIST_SUFFIXES):
        return "list"
    if suffix.endswith(_DETAIL_SUFFIXES):
        return "detail"
    final_segment = route.strip("/").rsplit("/", 1)[-1]
    if final_segment.startswith("<") and final_segment.endswith(">"):
        return "detail"
    if "<" not in route:
        return "list"
    return "other"


_STUB_CONVERTER = re.compile(r"<([^>]+)>")
_PLACEHOLDER = re.compile(r"\{[^}]+\}")
_MISSING = object()


def _placeholder(match: re.Match[str]) -> str:
    converter, colon, name = match.group(1).partition(":")
    return f"{{{name if colon else converter}}}"


def _lookup(mapping: Mapping[str, Any], candidate: Any) -> Any:
    for key in (candidate.name, candidate.route, candidate.view):
        if key is not None and key in mapping:
            return mapping[key]
    return _MISSING


def _view_model(view: str) -> tuple[Any, str | None]:
    """Read a model from a view class without instantiating it."""
    from django.utils.module_loading import import_string

    try:
        imported = import_string(view)
    except Exception:  # noqa: BLE001 - a bad view path must not fail the builder
        return _MISSING, f"could not import view {view}"
    if not inspect.isclass(imported):
        return _MISSING, f"view {view} is not a class"
    model = getattr(imported, "model", _MISSING)
    if model is not _MISSING and model is not None and not isinstance(model, property):
        return model, None
    queryset = getattr(imported, "queryset", _MISSING)
    if (
        queryset is not _MISSING
        and queryset is not None
        and not isinstance(queryset, property)
        and not inspect.isroutine(queryset)
    ):
        queryset_model = getattr(queryset, "model", _MISSING)
        if queryset_model is not _MISSING and queryset_model is not None:
            return queryset_model, None
        return _MISSING, f"queryset on {view} has no model"
    return _MISSING, f"view {view} has no model or queryset"


def _detail_rows(url: str, pks: Iterable[Any]) -> list[tuple[str, Any]] | None:
    if not _PLACEHOLDER.search(url):
        return [(url, pk) for pk in pks]
    try:
        urls = [url.format(pk=pk) for pk in pks]
    except (KeyError, IndexError, ValueError):
        return None
    if any(_PLACEHOLDER.search(item) for item in urls):
        return None
    return list(zip(urls, pks))


def _operation(method: Any) -> str | None:
    return {"POST": "insert", "PUT": "update", "PATCH": "update", "DELETE": "delete"}.get(method)


def _record(skipped: list[str] | None, candidate: PathCandidate, reason: str) -> None:
    if skipped is not None:
        skipped.append(f"{candidate.name or candidate.route}: {reason}")


def _write_cases(
    candidate: PathCandidate,
    model: Any,
    principals: list["Principal"],
    specs: list[Mapping[str, Any]],
    pks: Mapping[str, Iterable[Any]] | Iterable[Any] | None,
    pks_for_all: list[Any] | None,
    url: str,
    skipped: list[str] | None,
) -> list["WriteCase"]:
    from rlsparity import WriteCase

    cases: list[WriteCase] = []
    for spec in specs:
        if not isinstance(spec, Mapping):
            _record(skipped, candidate, "write spec is not a mapping")
            continue
        method = spec.get("method", "POST")
        operation = spec.get("operation")
        kind = operation if operation in ("insert", "update", "delete") else _operation(method)
        values = spec.get("values")
        data = spec.get("data")
        if kind == "insert":
            if values is None:
                _record(skipped, candidate, "write needs values")
                continue
            if _PLACEHOLDER.search(url):
                _record(skipped, candidate, "write route could not be formatted")
                continue
            cases += [
                WriteCase(p, url, model, None, values, method, data, operation) for p in principals
            ]
            continue
        if kind not in ("update", "delete"):
            _record(skipped, candidate, "write needs a method")
            continue
        if kind == "update" and values is None:
            _record(skipped, candidate, "write needs values")
            continue
        row_pks = _lookup(pks, candidate) if isinstance(pks, Mapping) else pks_for_all
        if row_pks is _MISSING or not row_pks:
            _record(skipped, candidate, "write needs pks")
            continue
        rows = _detail_rows(url, row_pks)
        if rows is None:
            _record(skipped, candidate, "write route could not be formatted")
            continue
        cases += [
            WriteCase(p, u, model, pk, values, method, data, operation)
            for p in principals
            for u, pk in rows
        ]
    return cases


def cases_from_paths(
    source: Any,
    principals: Iterable["Principal"],
    *,
    models: Mapping[str, Any] | None = None,
    pks: Mapping[str, Iterable[Any]] | Iterable[Any] | None = None,
    ids: Mapping[str, Any] | Any = None,
    writes: Mapping[str, Any] | None = None,
    ignore: Iterable[str] = (),
    infer_models: bool = False,
    next_url: Any = None,
    skipped: list[str] | None = None,
) -> list["Case | ListCase | WriteCase"]:
    """Build Case, ListCase and optional WriteCase objects from URL candidates.

    ``source`` is a Django URL conf (dotted path, module, or urlpatterns) or a
    sequence of ``PathCandidate``. It does not request URLs or register tests;
    unmapped or incomplete candidates are skipped.

    ``models``, ``pks`` and ``ids`` describe reads. An optional ``writes``
    mapping is looked up by candidate name, route, then view. Each value is a
    dict, or a list of dicts, with ``method``, ``values``, ``data`` and
    optionally ``operation``; method defaults to ``POST``. Inserts need
    ``values`` and emit ``pk=None``; updates and deletes reuse ``pks`` and format
    the route like a detail case.

    An explicit ``models`` entry always wins. With ``infer_models=True``, a
    candidate without one is resolved from the view class's ``model`` or
    ``queryset.model`` attribute, without instantiating the view. Failed
    inference is skipped; pass ``skipped`` to collect one reason per candidate.
    ``skipped`` also collects incomplete-construction reasons: a candidate with a
    model but no usable ``ids`` or ``pks``, a route that cannot be formatted, or
    a ``writes`` spec that produces no ``WriteCase``.

    ``next_url`` is attached to each built ``ListCase`` so paginated lists can
    follow later pages; you still pass the list to ``check_all``.

    .. code-block:: python

        cases = cases_from_paths(
            "myproject.urls", [Principal(alice, label="alice")],
            models={"notes:note-detail": Note}, pks=[alice_note.pk], ids="results.*.id",
            writes={"notes:note-list": {"values": {"title": "x"}}}, next_url=drf_next_url,
        )
        findings = rlsparity.check_all(cases)
    """
    principals = list(principals)
    models = models or {}
    if not principals or (not models and not infer_models):
        return []
    from rlsparity import Case, ListCase

    sequence = isinstance(source, Sequence) and not isinstance(source, str)
    candidates = list(source) if sequence else []
    if not sequence or (
        candidates and not all(isinstance(item, PathCandidate) for item in candidates)
    ):
        candidates = list(discover_paths(source))
    prefixes = DEFAULT_UNUSED_IGNORES + tuple(ignore)
    pks_for_all = None if isinstance(pks, Mapping) or pks is None else list(pks)
    pks = {key: list(value) for key, value in pks.items()} if isinstance(pks, Mapping) else pks

    cases: list[Case | ListCase | WriteCase] = []
    for candidate in candidates:
        fields = (candidate.route, candidate.name or "", candidate.view)
        if any(field.startswith(prefix) for prefix in prefixes for field in fields):
            continue
        if ".<format>" in candidate.route:
            continue
        model = _lookup(models, candidate)
        if model is _MISSING:
            if not infer_models:
                continue
            model, reason = _view_model(candidate.view)
            if model is _MISSING:
                if skipped is not None:
                    skipped.append(f"{candidate.name or candidate.route}: {reason}")
                continue
        url = _STUB_CONVERTER.sub(_placeholder, candidate.route)
        if candidate.kind == "list":
            ids_value = _lookup(ids, candidate) if isinstance(ids, Mapping) else ids
            if ids_value is None or ids_value is _MISSING:
                _record(skipped, candidate, "list needs ids")
            elif _PLACEHOLDER.search(url):
                _record(skipped, candidate, "list route has a placeholder")
            else:
                cases += [ListCase(p, url, model, ids_value, next_url=next_url) for p in principals]
        elif candidate.kind == "detail":
            row_pks = _lookup(pks, candidate) if isinstance(pks, Mapping) else pks_for_all
            if row_pks is _MISSING or not row_pks:
                _record(skipped, candidate, "detail needs pks")
            else:
                rows = _detail_rows(url, row_pks)
                if rows is None:
                    _record(skipped, candidate, "detail route could not be formatted")
                else:
                    cases += [Case(p, u, model, pk) for p in principals for u, pk in rows]
        if writes:
            spec = _lookup(writes, candidate)
            if spec is not _MISSING:
                specs = spec if isinstance(spec, list) else [spec]
                cases += _write_cases(
                    candidate, model, principals, specs, pks, pks_for_all, url, skipped
                )
    return cases
