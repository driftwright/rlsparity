"""Pytest plugin providing the ``rlsparity`` fixture."""

from dataclasses import replace

import pytest
from django.conf import settings
from django.db import connection, transaction

from rlsparity.compare import GAP, OK, STRICTER, compare
from rlsparity.labels import principal_label
from rlsparity.preconditions import check_preconditions
from rlsparity.probes import (
    DEFAULT_ALLOWED_STATUSES,
    DEFAULT_DENIED_STATUSES,
    probe_view,
    row_visible,
)

FINDINGS = []
ERRORS = []


def _principal(principal):
    """Treat an ``AnonymousUser`` exactly like ``Principal(None)``, keeping the label."""
    if getattr(principal.user, "is_anonymous", False) is True:
        return replace(principal, user=None)
    return principal


def _method(case):
    method = getattr(case, "method", "GET") or "GET"
    return method.upper() if isinstance(method, str) else "GET"


def _error_message(case, error):
    label = principal_label(_principal(case.principal))
    return f"ERROR  {_method(case)} {case.url}  as {label}\n       {type(error).__name__}: {error}"


class ParityFailure(AssertionError):
    """A parity check found a failing case, or a case could not be checked."""

    def __init__(self, *findings, errors=()):
        self.findings = list(findings)
        self.errors = list(errors)
        blocks = [finding.message for finding in self.findings if finding.is_failure]
        blocks.extend(_error_message(case, error) for case, error in self.errors)
        super().__init__("\n\n".join(blocks))


class ParityChecker:
    """Run RLS parity checks for one test client and database connection.

    The bypass role (``rlsparity_bypass``) needs SELECT on every table the
    requested view touches, and the enforced role needs SELECT on the checked
    table. Preconditions only verify the checked table.
    """

    def __init__(self, client, connection, config):
        self.client = client
        self.connection = connection
        self.config = config

    def check(self, case):
        """Check one case, return its finding, and raise ParityFailure on a GAP.

        The client is logged out after every case, including failures, so no
        case inherits the previous principal's session. An anonymous-user
        principal behaves like ``Principal(None)`` while keeping its label.

        The bypass role (``rlsparity_bypass``) needs SELECT on every table the
        requested view touches, and the enforced role needs SELECT on the
        checked table. Preconditions only verify the checked table.
        """
        config = self.config
        context = config.get("context")
        principal = _principal(case.principal)
        meta = getattr(case.model, "_meta", None)
        model = getattr(meta, "label", None) or getattr(case.model, "__name__", str(case.model))
        who = principal_label(principal)

        conn, user = self.connection, principal.user
        allowed = config.get("allowed_statuses", DEFAULT_ALLOWED_STATUSES)
        denied = config.get("denied_statuses", DEFAULT_DENIED_STATUSES)
        try:
            with transaction.atomic(using=conn.alias):
                check_preconditions(conn, case.model, case.pk, context=context, user=user)
                visible = row_visible(
                    case.model, case.pk, principal, connection=conn, context=context
                )
                method = _method(case)
                outcome = probe_view(
                    self.client, conn, principal, case.url,
                    method=method, data=case.data,
                    context=context, allowed_statuses=allowed, denied_statuses=denied,
                )  # fmt: skip
                finding = compare(
                    outcome.allowed, visible, url=case.url, principal=who, method=method,
                    view_status=outcome.status, model=model, pk=case.pk,
                )  # fmt: skip
                FINDINGS.append(finding)
        finally:
            self.client.logout()

        if finding.is_failure:
            raise ParityFailure(finding)
        return finding

    def check_all(self, cases):
        """Run every case and return their findings, raising once at the end.

        Each case gets its own savepoint. A ParityFailure records its failing
        findings; any other exception is recorded as an error for its case, and
        the run continues with the next case.
        """
        findings, errors = [], []
        for case in cases:
            try:
                findings.append(self.check(case))
            except ParityFailure as failure:
                findings.extend(failure.findings)
            except Exception as error:  # noqa: BLE001 - any failure is reported, then the run continues
                errors.append((case, error))
                ERRORS.append((case, error))

        if errors or any(finding.is_failure for finding in findings):
            raise ParityFailure(*(f for f in findings if f.is_failure), errors=errors)
        return findings


def pytest_sessionstart(session):
    FINDINGS.clear()
    ERRORS.clear()


def pytest_terminal_summary(terminalreporter):
    if not FINDINGS and not ERRORS:
        return

    gaps = sum(finding.verdict == GAP for finding in FINDINGS)
    stricter = sum(finding.verdict == STRICTER for finding in FINDINGS)
    ok = sum(finding.verdict == OK for finding in FINDINGS)
    total = len(FINDINGS) + len(ERRORS)
    terminalreporter.write_sep("=", "rlsparity")
    terminalreporter.write_line(
        f"{total} cases checked: {gaps} gap, {stricter} stricter, {ok} ok, {len(ERRORS)} errored"
    )
    for finding in FINDINGS:
        if finding.verdict == STRICTER:
            terminalreporter.write_line(finding.message)
    for case, error in ERRORS:
        terminalreporter.write_line(_error_message(case, error))


@pytest.fixture
def rlsparity(db, client):
    return ParityChecker(client, connection, getattr(settings, "RLSPARITY", {}))
