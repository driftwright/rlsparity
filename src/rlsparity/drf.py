"""Django REST framework adapter: response helpers and an ``APIClient`` checker.

Import this module from your tests. Core rlsparity never imports
``rest_framework``; the only import happens lazily inside
:func:`api_parity_checker`.
"""

from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import urlsplit

from rlsparity.plugin import ParityChecker

DRF_ALLOWED_STATUSES = frozenset({200, 201, 202, 204})
DRF_DENIED_STATUSES = frozenset({401, 403, 404})


def drf_ids(field: str = "id") -> Callable[[Any], list[Any]]:
    """Return a response-to-ids callable for DRF list responses.

    Accepts a top-level JSON list and a paginated object with a ``results``
    list (PageNumberPagination, LimitOffsetPagination and CursorPagination all
    use that envelope). Any other shape raises :class:`ValueError`.
    """

    def extract(response: Any) -> list[Any]:
        payload = response.json()
        if isinstance(payload, list):
            items = payload
        elif isinstance(payload, dict) and isinstance(payload.get("results"), list):
            items = payload["results"]
        else:
            raise ValueError(  # noqa: TRY004 - the response shape is a value problem
                "unsupported response shape for drf_ids: expected a top-level JSON list "
                "or an object with a 'results' list"
            )

        ids: list[Any] = []
        for item in items:
            if not isinstance(item, dict) or field not in item:
                raise ValueError(f"item missing field {field!r}")
            ids.append(item[field])
        return ids

    return extract


def drf_next_url(response: Any) -> str | None:
    """Return the next page as a path plus query, or ``None`` at the last page.

    DRF builds an absolute URL from the request host. Dropping the scheme and
    host keeps the request on the test client's own host.
    """
    following = response.json().get("next")
    if not following:
        return None
    parts = urlsplit(following)
    return parts.path + (f"?{parts.query}" if parts.query else "")


def api_parity_checker(connection: Any, config: Mapping[str, Any]) -> ParityChecker:
    """Build a :class:`~rlsparity.plugin.ParityChecker` on a DRF ``APIClient``.

    DRF answers 401 when the first authentication class sends an
    ``authenticate_header``, so the default denied set includes 401 alongside
    403 and 404. The defaults are merged into a copy of ``config``; statuses set
    explicitly in ``RLSPARITY`` always win.
    """
    from rest_framework.test import APIClient

    merged = dict(config)
    merged.setdefault("allowed_statuses", DRF_ALLOWED_STATUSES)
    merged.setdefault("denied_statuses", DRF_DENIED_STATUSES)
    return ParityChecker(APIClient(), connection, merged)
