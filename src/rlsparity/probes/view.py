"""Ask a Django view what it allows a principal under the bypass role."""

from dataclasses import dataclass
from typing import Any

from rlsparity.roles import BYPASS_ROLE, as_role

DEFAULT_ALLOWED_STATUSES = frozenset({200})
DEFAULT_DENIED_STATUSES = frozenset({403, 404})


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


def _describe(principal):
    if principal.label:
        return principal.label
    return "anonymous" if principal.user is None else f"user pk {principal.user.pk}"


def probe_view(
    client, connection, principal, url, *, context=None,
    allowed_statuses=DEFAULT_ALLOWED_STATUSES, denied_statuses=DEFAULT_DENIED_STATUSES,
):
    """Request ``url`` as ``principal`` under the bypass role and classify it.

    ``principal.user`` must be a saved Django user when not ``None``; ``None`` is
    anonymous. Login happens before the role switch, only the GET runs inside it,
    and redirects are not followed. A status in neither set raises
    :class:`UnclassifiedStatusError`; view exceptions propagate.
    """
    if allowed_statuses & denied_statuses:
        raise ValueError(f"status sets overlap: {sorted(allowed_statuses & denied_statuses)}")

    if principal.user is None:
        client.logout()
    else:
        client.force_login(principal.user)

    with as_role(connection, BYPASS_ROLE, context=context, user=principal.user):
        response = client.get(url)

    if response.status_code in allowed_statuses:
        return ViewOutcome(True, response.status_code, response)
    if response.status_code in denied_statuses:
        return ViewOutcome(False, response.status_code, response)
    raise UnclassifiedStatusError(
        f"{_describe(principal)} got unclassified status {response.status_code} for {url}; "
        f"allowed={sorted(allowed_statuses)}, denied={sorted(denied_statuses)}"
    )


def probe_view_ids(
    client, connection, principal, url, *, extract_ids, context=None,
    allowed_statuses=DEFAULT_ALLOWED_STATUSES, denied_statuses=DEFAULT_DENIED_STATUSES,
):
    """Like :func:`probe_view`, also extracting ids from an allowed response.

    ``extract_ids(response)`` is called only when the response is allowed; a
    denied response yields an empty ``ids``.
    """
    outcome = probe_view(
        client, connection, principal, url, context=context,
        allowed_statuses=allowed_statuses, denied_statuses=denied_statuses,
    )
    ids = frozenset(extract_ids(outcome.response)) if outcome.allowed else frozenset()
    return ViewIdsOutcome(outcome.allowed, outcome.status, outcome.response, ids)
