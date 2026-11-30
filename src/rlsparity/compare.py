"""Pure comparison of a view outcome with row visibility under RLS.

The view is observed with RLS bypassed; row visibility is observed under the
enforced role. Only those two booleans decide the verdict. Everything else on
``Finding`` is case context used for reporting.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

GAP = "GAP"
STRICTER = "STRICTER"
OK = "OK"

__all__ = [
    "GAP",
    "OK",
    "STRICTER",
    "Finding",
    "ListFinding",
    "WriteFinding",
    "compare",
    "compare_ids",
    "compare_write",
    "verdict",
]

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

    def __post_init__(self) -> None:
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


def _ids_verdict(view_ids: set[Any], visible_ids: set[Any]) -> str:
    if view_ids - visible_ids:
        return GAP
    if visible_ids - view_ids:
        return STRICTER
    return OK


@dataclass
class ListFinding:
    """The verdict for one list case, plus the id sets and reporting context."""

    verdict: str
    url: str
    view_ids: list[Any]
    visible_ids: list[Any]
    method: str | None = None
    principal: str | None = None
    view_status: int | None = None
    model: str | None = None
    follows_next: bool = False

    def __post_init__(self) -> None:
        self.view_ids = sorted(self.view_ids)
        self.visible_ids = sorted(self.visible_ids)
        expected = _ids_verdict(set(self.view_ids), set(self.visible_ids))
        if self.verdict != expected:
            raise ValueError(
                f"inconsistent verdict {self.verdict!r}: view_ids={self.view_ids!r}, "
                f"visible_ids={self.visible_ids!r} imply {expected!r}"
            )

    @property
    def leaked(self) -> list[Any]:
        """Ids the view returns that the policy hides, sorted."""
        return sorted(set(self.view_ids) - set(self.visible_ids))

    @property
    def omitted(self) -> list[Any]:
        """Ids the policy allows that the view omits, sorted."""
        return sorted(set(self.visible_ids) - set(self.view_ids))

    @property
    def is_failure(self) -> bool:
        """Only a GAP is a test failure; STRICTER and OK are not."""
        return self.verdict == GAP

    @property
    def message(self) -> str:
        """A report message; empty for OK."""
        if self.verdict == OK:
            return ""

        who = self.principal or "the principal"
        if self.verdict == GAP:
            detail = (
                f"{self._view_outcome()} with RLS bypassed; leaked ids "
                f"{self.leaked} from model {self.model or 'the table'} to {who} under RLS"
            )
            if self.omitted:
                detail += f"; policy also allows omitted ids {self.omitted}"
        else:
            detail = (
                f"{self._view_outcome()} with RLS bypassed; policy allows omitted ids "
                f"{self.omitted} to {who} under RLS"
            )
            if not self.follows_next:
                detail += "; those ids may be on a later page; pass next_url to check them"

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
        return "view returned ids"


def compare_ids(
    view_ids: Iterable[Any],
    visible_ids: Iterable[Any],
    *,
    url: str,
    principal: str | None = None,
    method: str | None = None,
    view_status: int | None = None,
    model: str | None = None,
    follows_next: bool = False,
) -> ListFinding:
    """Compare the ids a list view returns with the ids the policy allows."""
    view, visible = set(view_ids), set(visible_ids)
    return ListFinding(
        verdict=_ids_verdict(view, visible),
        url=url,
        view_ids=sorted(view),
        visible_ids=sorted(visible),
        method=method,
        principal=principal,
        view_status=view_status,
        model=model,
        follows_next=follows_next,
    )


@dataclass
class WriteFinding:
    """The verdict for one write case, plus the reporting context."""

    verdict: str
    url: str
    operation: str
    view_allowed: bool
    policy_allowed: bool
    method: str | None = None
    principal: str | None = None
    view_status: int | None = None
    model: str | None = None
    pk: Any = None

    @property
    def is_failure(self) -> bool:
        """Only a GAP is a test failure; STRICTER and OK are not."""
        return self.verdict == GAP

    def __post_init__(self) -> None:
        expected = verdict(self.view_allowed, self.policy_allowed)
        if self.verdict != expected:
            raise ValueError(
                f"inconsistent verdict {self.verdict!r}: view_allowed="
                f"{self.view_allowed!r}, policy_allowed={self.policy_allowed!r} "
                f"imply {expected!r}"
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
                f"policy rejects {self._action()} for {who} under RLS"
            )
        else:
            detail = (
                f"{self._view_outcome()} with RLS bypassed; "
                f"policy allows {self._action()} for {who} under RLS"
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

    def _action(self) -> str:
        if self.pk is None:
            return f"the {self.operation}"
        if self.model is not None:
            return f"the {self.operation} of {self.model}.{self.pk}"
        return f"the {self.operation} of row {self.pk}"


def compare_write(
    view_allowed: bool,
    policy_allowed: bool,
    *,
    url: str,
    operation: str,
    principal: str | None = None,
    method: str | None = None,
    view_status: int | None = None,
    model: str | None = None,
    pk: Any = None,
) -> WriteFinding:
    """Apply the verdict table to a write and attach the case context for reporting."""
    return WriteFinding(
        verdict=verdict(view_allowed, policy_allowed),
        url=url,
        operation=operation,
        view_allowed=view_allowed,
        policy_allowed=policy_allowed,
        method=method,
        principal=principal,
        view_status=view_status,
        model=model,
        pk=pk,
    )
