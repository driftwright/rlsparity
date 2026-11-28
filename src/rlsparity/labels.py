"""Format a principal for messages."""


def principal_label(principal):
    """Return the principal's label, or an identity-based fallback.

    An empty label counts as missing.
    """
    if principal.label:
        return principal.label
    return "anonymous" if principal.user is None else f"user pk {principal.user.pk}"
