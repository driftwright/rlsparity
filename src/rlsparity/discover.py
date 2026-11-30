"""List candidates from a Django URL conf for hand-written parity cases.

Import this from your tests. It only inspects a Django URL conf; it does not
request URLs and does not register cases.
"""

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any

from django.urls import get_resolver
from django.urls.resolvers import RegexPattern, URLPattern, URLResolver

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
    if isinstance(urlconf, (list, tuple)):
        resolver = URLResolver(RegexPattern(r"^/"), urlconf)
    else:
        resolver = get_resolver(urlconf)
    return tuple(_walk(resolver, "", ()))


def unused_paths(
    urlconf: Any, used: Iterable[str], *, ignore: Iterable[str] = ()
) -> tuple[PathCandidate, ...]:
    """Return candidates whose route or name was not used.

    Query strings are stripped, converters match one path segment, and
    ``ignore`` prefixes extend :data:`DEFAULT_UNUSED_IGNORES`.
    """
    prefixes = DEFAULT_UNUSED_IGNORES + tuple(ignore)
    values = [value for value in used if isinstance(value, str)]
    stripped = [value.split("?", 1)[0] for value in values]
    names = set(values)
    return tuple(
        candidate
        for candidate in discover_paths(urlconf)
        if not _ignored(candidate, prefixes) and not _used(candidate, stripped, names)
    )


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
    parts = _CONVERTER.split(route)
    return re.compile("[^/]+".join(re.escape(part) for part in parts))


def _walk(
    resolver: URLResolver, prefix: str, namespaces: tuple[str, ...]
) -> Iterator[PathCandidate]:
    for entry in resolver.url_patterns:
        if isinstance(entry, URLResolver):
            namespace = entry.namespace
            child_namespaces = namespaces + (namespace,) if namespace else namespaces
            yield from _walk(entry, prefix + _normalise_piece(str(entry.pattern)), child_namespaces)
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
