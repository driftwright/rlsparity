"""Public API for rlsparity."""

from dataclasses import dataclass
from typing import Any

from rlsparity.preconditions import (
    NegativeControlFailed,
    PreconditionError,
    RLSNotActive,
    RoleHasBypassRLS,
    RoleOwnsTable,
    check_preconditions,
)
from rlsparity.roles import BYPASS_ROLE, ENFORCED_ROLE, as_role, ensure_roles

__all__ = [
    "BYPASS_ROLE",
    "ENFORCED_ROLE",
    "Case",
    "NegativeControlFailed",
    "PreconditionError",
    "Principal",
    "RLSNotActive",
    "RoleHasBypassRLS",
    "RoleOwnsTable",
    "as_role",
    "check_preconditions",
    "ensure_roles",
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
