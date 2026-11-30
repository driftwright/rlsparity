"""List candidates from a Django URL conf for hand-written parity cases.

Import this from your tests. It only inspects a Django URL conf; it does not
request URLs and does not register cases.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from django.urls import get_resolver
from django.urls.resolvers import RegexPattern, RoutePattern, URLPattern, URLResolver

_LIST_SUFFIXES = ("-list", "_list")
_DETAIL_SUFFIXES = ("-detail", "_detail")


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


def _walk(
    resolver: URLResolver, prefix: str, namespaces: tuple[str, ...]
) -> Iterator[PathCandidate]:
    for entry in resolver.url_patterns:
        if isinstance(entry, URLResolver):
            namespace = entry.namespace
            child_namespaces = namespaces + (namespace,) if namespace else namespaces
            yield from _walk(entry, prefix + str(entry.pattern), child_namespaces)
        elif isinstance(entry, URLPattern):
            route = _normalise_route(prefix + str(entry.pattern))
            name = _join_name(namespaces, entry.name)
            yield PathCandidate(
                route=route,
                name=name,
                kind=_classify(entry, route, name),
                view=entry.lookup_str,
            )


def _normalise_route(route: str) -> str:
    route = "/" + route.lstrip("/")
    while "//" in route:
        route = route.replace("//", "/")
    return route


def _join_name(namespaces: tuple[str, ...], name: str | None) -> str | None:
    if name is None:
        return None
    return ":".join((*namespaces, name))


def _classify(pattern: URLPattern, route: str, name: str | None) -> str:
    """Apply the documented name-suffix and path-shape rules, in order."""
    suffix = name.rsplit(":", 1)[-1] if name else ""
    if suffix.endswith(_LIST_SUFFIXES):
        return "list"
    if suffix.endswith(_DETAIL_SUFFIXES):
        return "detail"
    if not isinstance(pattern.pattern, RoutePattern):
        return "other"
    final_segment = route.strip("/").rsplit("/", 1)[-1]
    if final_segment.startswith("<") and final_segment.endswith(">"):
        return "detail"
    if "<" not in route:
        return "list"
    return "other"
