"""Public API for rlsparity."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from rlsparity.compare import (
    Finding,
    ListFinding,
    WriteFinding,
    compare,
    compare_ids,
    compare_write,
)
from rlsparity.grants import Grant, check_grants, missing_grants
from rlsparity.plugin import ParityChecker, ParityFailure
from rlsparity.preconditions import (
    MissingGrants,
    NegativeControlFailed,
    PolicyUsesDatabaseUser,
    PreconditionError,
    RLSNotActive,
    RoleHasBypassRLS,
    RoleMissingWriteGrant,
    RoleOwnsTable,
    check_preconditions,
    check_write_privilege,
)
from rlsparity.probes import probe_view, probe_view_ids, row_visible, visible_ids, write_allowed
from rlsparity.report import SCHEMA_VERSION, build_report, write_report
from rlsparity.roles import BYPASS_ROLE, ENFORCED_ROLE, as_role, ensure_roles

__all__ = [
    "BYPASS_ROLE",
    "ENFORCED_ROLE",
    "SCHEMA_VERSION",
    "Case",
    "Finding",
    "Grant",
    "ListCase",
    "ListFinding",
    "MissingGrants",
    "NegativeControlFailed",
    "ParityChecker",
    "ParityFailure",
    "PolicyUsesDatabaseUser",
    "PreconditionError",
    "Principal",
    "RLSNotActive",
    "RoleHasBypassRLS",
    "RoleMissingWriteGrant",
    "RoleOwnsTable",
    "WriteCase",
    "WriteFinding",
    "as_role",
    "build_report",
    "case_matrix",
    "check_grants",
    "check_preconditions",
    "check_write_privilege",
    "compare",
    "compare_ids",
    "compare_write",
    "ensure_roles",
    "missing_grants",
    "probe_view",
    "probe_view_ids",
    "row_visible",
    "visible_ids",
    "write_allowed",
    "write_report",
]


@dataclass
class Principal:
    """A user whose view of the data is being checked.

    ``user=None`` means an anonymous principal.
    """

    user: Any = None
    label: str | None = None


@dataclass
class Case:
    """A single URL/model pair to check for an RLS parity gap."""

    principal: Principal
    url: str
    model: Any
    pk: Any
    method: str = "GET"
    data: Any = None


def case_matrix(
    principals: Iterable[Principal],
    *,
    model: Any,
    pks: Iterable[Any],
    url: str | Callable[[Any], str],
    method: str = "GET",
    data: Any = None,
) -> list[Case]:
    """Build one detail case for every principal and row, principal-major.

    ``url`` is a format string containing ``{pk}`` or a callable that receives
    the pk. Rows and principals may be any iterable, including generators.

    .. code-block:: python

        findings = rlsparity.check_all(
            case_matrix(
                [Principal(alice, label="alice"), Principal(bob, label="bob")],
                model=Note,
                pks=[alice_note.pk, bob_note.pk],
                url="/notes/{pk}/",
            )
        )
    """
    if isinstance(url, str):
        if "{pk}" not in url:
            raise ValueError("url must contain '{pk}' when it is a format string")

        def format_url(pk: Any) -> str:
            return url.format(pk=pk)

        build_url: Callable[[Any], str] = format_url
    elif callable(url):
        build_url = url
    else:
        raise TypeError("url must be a format string with '{pk}' or a callable")

    pks = list(pks)
    return [
        Case(principal=principal, url=build_url(pk), model=model, pk=pk, method=method, data=data)
        for principal in principals
        for pk in pks
    ]


@dataclass
class ListCase:
    """A list endpoint whose returned row ids are compared with the policy."""

    principal: Principal
    url: str
    model: Any
    ids: Any
    method: str = "GET"
    data: Any = None
    next_url: Any = None


@dataclass
class WriteCase:
    """A create, update or delete endpoint checked against the write policy."""

    principal: Principal
    url: str
    model: Any
    pk: Any = None
    values: Any = None
    method: str = "POST"
    data: Any = None
    operation: str | None = None
