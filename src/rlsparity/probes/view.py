"""Ask a Django view what it allows a principal under the bypass role."""

from dataclasses import dataclass
from typing import Any

from django.db import transaction

from rlsparity.labels import principal_label
from rlsparity.roles import BYPASS_ROLE, as_role

DEFAULT_ALLOWED_STATUSES = frozenset({200})
DEFAULT_DENIED_STATUSES = frozenset({403, 404})
SUPPORTED_METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE"})


class UnclassifiedStatusError(RuntimeError):
    """A response status is in neither the allowed nor the denied set."""


@dataclass(frozen=True)
class ViewOutcome:
    allowed: bool
    status: int
    response: Any


@dataclass(frozen=True)
class ViewIdsOutcome(ViewOutcome):
    ids: frozenset = frozenset()


def probe_view(
    client,
    connection,
    principal,
    url,
    *,
    method="GET",
    data=None,
    context=None,
    allowed_statuses=DEFAULT_ALLOWED_STATUSES,
    denied_statuses=DEFAULT_DENIED_STATUSES,
):
    """Request ``url`` as ``principal`` under the bypass role and classify it.

    ``principal.user`` must be a saved Django user when not ``None``; ``None`` is
    anonymous. ``method`` is case-insensitive and must be GET, POST, PUT, PATCH
    or DELETE; ``data`` is forwarded to the matching test-client call. Login
    happens before the role switch, only the request runs inside it, and
    redirects are not followed. Non-GET requests run in a savepoint that is
    always rolled back, so their database writes do not survive. A status in
    neither set raises :class:`UnclassifiedStatusError`; view exceptions
    propagate.
    """
    if not isinstance(method, str):
        raise TypeError(f"unsupported method: {method!r}")
    method = method.upper()
    if method not in SUPPORTED_METHODS:
        raise ValueError(f"unsupported method: {method!r}")
    if allowed_statuses & denied_statuses:
        raise ValueError(f"status sets overlap: {sorted(allowed_statuses & denied_statuses)}")

    if principal.user is None:
        client.logout()
    else:
        client.force_login(principal.user)

    request = getattr(client, method.lower())
    with as_role(connection, BYPASS_ROLE, context=context, user=principal.user):
        if method == "GET":
            response = request(url) if data is None else request(url, data)
        else:
            with transaction.atomic(using=connection.alias):
                response = request(url) if data is None else request(url, data)
                transaction.set_rollback(True, using=connection.alias)

    if response.status_code in allowed_statuses:
        return ViewOutcome(True, response.status_code, response)
    if response.status_code in denied_statuses:
        return ViewOutcome(False, response.status_code, response)
    raise UnclassifiedStatusError(
        f"{principal_label(principal)} got unclassified status {response.status_code} for {url}; "
        f"allowed={sorted(allowed_statuses)}, denied={sorted(denied_statuses)}"
    )


def probe_view_ids(
    client,
    connection,
    principal,
    url,
    *,
    method="GET",
    data=None,
    extract_ids,
    context=None,
    allowed_statuses=DEFAULT_ALLOWED_STATUSES,
    denied_statuses=DEFAULT_DENIED_STATUSES,
):
    """Like :func:`probe_view`, also extracting ids from an allowed response.

    ``extract_ids(response)`` is called only when the response is allowed; a
    denied response yields an empty ``ids``.
    """
    outcome = probe_view(
        client,
        connection,
        principal,
        url,
        method=method,
        data=data,
        context=context,
        allowed_statuses=allowed_statuses,
        denied_statuses=denied_statuses,
    )
    ids = frozenset(extract_ids(outcome.response)) if outcome.allowed else frozenset()
    return ViewIdsOutcome(outcome.allowed, outcome.status, outcome.response, ids)
