"""Public API for rlsparity."""

from dataclasses import dataclass
from typing import Any

__all__ = ["Principal", "Case"]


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
