"""Format a principal for messages."""

from typing import Any


def principal_label(principal: Any) -> str:
    """Return the principal's label, or an identity-based fallback.

    An empty label counts as missing.
    """
    if principal.label:
        return principal.label
    return "anonymous" if principal.user is None else f"user pk {principal.user.pk}"
