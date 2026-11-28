"""Pure comparison of a view outcome with row visibility under RLS.

The view is observed with RLS bypassed; row visibility is observed under the
enforced role. Only those two booleans decide the verdict. Everything else on
``Finding`` is case context used for reporting.
"""

from dataclasses import dataclass
from typing import Any

GAP = "GAP"
STRICTER = "STRICTER"
OK = "OK"

__all__ = ["GAP", "OK", "STRICTER", "Finding", "compare", "verdict"]

# (view_allowed, row_visible) -> verdict
_VERDICT_TABLE = {
    (True, False): GAP,
    (False, True): STRICTER,
    (True, True): OK,
    (False, False): OK,
}


def verdict(view_allowed: bool, row_visible: bool) -> str:
    """Return GAP, STRICTER or OK for one single-row comparison."""
    return _VERDICT_TABLE[(bool(view_allowed), bool(row_visible))]


@dataclass
class Finding:
    """The verdict for one case, plus the context needed to report it."""

    verdict: str
    url: str
    view_allowed: bool
    row_visible: bool
    method: str | None = None
    principal: str | None = None
    view_status: int | None = None
    model: str | None = None
    pk: Any = None

    @property
    def is_failure(self) -> bool:
        """Only a GAP is a test failure; STRICTER and OK are not."""
        return self.verdict == GAP

    def __post_init__(self):
        expected = verdict(self.view_allowed, self.row_visible)
        if self.verdict != expected:
            raise ValueError(
                f"inconsistent verdict {self.verdict!r}: view_allowed="
                f"{self.view_allowed!r}, row_visible={self.row_visible!r} imply {expected!r}"
            )

    @property
    def message(self) -> str:
        """A report message; empty for OK."""
        if self.verdict == OK:
            return ""

        who = self.principal or "the principal"
        if self.verdict == GAP:
            detail = (
                f"{self._view_outcome()} with RLS bypassed; "
                f"policy hides {self._target()} from {who} under RLS"
            )
        else:
            detail = (
                f"{self._view_outcome()} with RLS bypassed; "
                f"policy allows {self._target()} for {who} under RLS"
            )

        indent = " " * (len(self.verdict) + 2)
        return f"{self.verdict}  {self._case_line()}\n{indent}{detail}"

    def _case_line(self) -> str:
        if self.method:
            line = f"{self.method.upper()} {self.url}"
        else:
            line = self.url
        if self.principal:
            line += f"  as {self.principal}"
        return line

    def _view_outcome(self) -> str:
        if self.view_status is not None:
            return f"view returned {self.view_status}"
        return "view allowed the request" if self.view_allowed else "view denied the request"

    def _target(self) -> str:
        if self.model is not None and self.pk is not None:
            return f"{self.model}.{self.pk}"
        if self.pk is not None:
            return f"row {self.pk}"
        return "the row"


def compare(
    view_allowed: bool,
    row_visible: bool,
    *,
    url: str,
    principal: str | None = None,
    method: str | None = None,
    view_status: int | None = None,
    model: str | None = None,
    pk: Any = None,
) -> Finding:
    """Apply the verdict table and attach the case context for reporting."""
    return Finding(
        verdict=verdict(view_allowed, row_visible),
        url=url,
        view_allowed=view_allowed,
        row_visible=row_visible,
        method=method,
        principal=principal,
        view_status=view_status,
        model=model,
        pk=pk,
    )
