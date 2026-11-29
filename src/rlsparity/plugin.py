"""Pytest plugin providing the ``rlsparity`` fixture."""

from dataclasses import replace
from typing import Any

import pytest
from django.conf import settings
from django.db import connection, transaction

from rlsparity.compare import (
    GAP,
    OK,
    STRICTER,
    Finding,
    ListFinding,
    WriteFinding,
    compare,
    compare_ids,
    compare_write,
)
from rlsparity.grants import Grant, missing_grants
from rlsparity.identifiers import single_pk_column
from rlsparity.labels import principal_label
from rlsparity.preconditions import (
    MissingGrants,
    check_row_precondition,
    check_table_preconditions,
    check_write_privilege,
)
from rlsparity.probes import (
    DEFAULT_ALLOWED_STATUSES,
    DEFAULT_DENIED_STATUSES,
    probe_view,
    probe_view_ids,
    row_visible,
    visible_ids,
    write_allowed,
)
from rlsparity.report import (
    OPERATIONS,
    Record,
    build_report,
    error_case_message,
    summary_table,
    write_report,
)

FINDINGS: list[Finding | ListFinding | WriteFinding] = []
ERRORS: list[tuple[Any, BaseException]] = []
RECORDS: list[Record] = []
MISSING_GRANTS: list[Grant] = []


def _principal(principal):
    """Treat an ``AnonymousUser`` exactly like ``Principal(None)``, keeping the label."""
    if getattr(principal.user, "is_anonymous", False) is True:
        return replace(principal, user=None)
    return principal


def _method(case):
    method = getattr(case, "method", "GET") or "GET"
    return method.upper() if isinstance(method, str) else "GET"


def _operation(case):
    """Resolve the write operation, defaulting from the request method."""
    operation = getattr(case, "operation", None) or OPERATIONS.get(_method(case))
    if operation not in ("insert", "update", "delete"):
        raise ValueError(f"unsupported write operation {operation!r} for method {_method(case)!r}")
    return operation


def _error_message(case, error):
    """Format the two-line ERROR text used by the terminal summary."""
    return error_case_message(case, error)


def _id_extractor(ids):
    """Return a response-to-ids callable for a dotted path or a callable."""
    if callable(ids):
        return ids
    parts = ids.split(".")
    return lambda response: _walk_path(response.json(), parts)


def _walk_path(value, parts):
    """Walk a dotted path over decoded JSON; ``*`` iterates a list."""
    if not parts:
        return [value]
    head, rest = parts[0], parts[1:]
    if head == "*":
        if not isinstance(value, list):
            raise ValueError(f"cannot iterate {type(value).__name__} with '*'")
        return [item for entry in value for item in _walk_path(entry, rest)]
    if not isinstance(value, dict):
        raise ValueError(  # noqa: TRY004 - every bad dotted path is a ValueError
            f"expected an object for {head!r}, got {type(value).__name__}"
        )
    if head not in value:
        raise ValueError(f"missing key {head!r}")
    return _walk_path(value[head], rest)


def _normalise_ids(model, ids):
    """Convert view ids to the model pk type so they compare with database values."""
    to_python = model._meta.pk.to_python
    return [to_python(value) for value in ids]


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
        self._checked_tables: set[tuple[Any, Any]] | None = None

    def _preconditions(self, conn, model, pk=None, context=None, user=None):
        """Run the table checks at most once per table inside ``check_all``."""
        if pk is None:
            single_pk_column(model._meta)
        memo = self._checked_tables
        key = (conn.alias, model._meta.db_table)
        if memo is None or key not in memo:
            check_table_preconditions(conn, model)
            if memo is not None:
                memo.add(key)
        if pk is not None:
            check_row_precondition(conn, model, pk, context=context, user=user)

    def missing_grants(self, cases, extra_tables=()):
        """Return the grants the parity roles still need for these cases.

        Uses the checker's connection and executes nothing.
        """
        grants = missing_grants(self.connection, cases, extra_tables=extra_tables)
        MISSING_GRANTS.extend(grants)
        return grants

    def check(self, case):
        """Check one case, return its finding, and raise ParityFailure on a GAP.

        Accepts a ``Case``, ``ListCase`` or ``WriteCase``. The client is logged
        out after every case, including failures, so no case inherits the
        previous principal's session. An anonymous-user principal behaves like
        ``Principal(None)`` while keeping its label.

        The bypass role (``rlsparity_bypass``) needs SELECT on every table the
        requested view touches, and the enforced role needs SELECT on the
        checked table. Write cases also need the matching write grant on both
        roles. Preconditions only verify the checked table.
        """
        if hasattr(case, "operation"):
            return self._check_write(case)
        if hasattr(case, "ids"):
            return self._check_list(case)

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
                self._preconditions(conn, case.model, case.pk, context=context, user=user)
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
                RECORDS.append(finding)
        finally:
            self.client.logout()

        if finding.is_failure:
            raise ParityFailure(finding)
        return finding

    def _check_write(self, case):
        """Check one write case: compare the view write with the policy write."""
        config = self.config
        context = config.get("context")
        principal = _principal(case.principal)
        meta = getattr(case.model, "_meta", None)
        model = getattr(meta, "label", None) or getattr(case.model, "__name__", str(case.model))
        who = principal_label(principal)
        operation = _operation(case)

        conn, user = self.connection, principal.user
        allowed = config.get("allowed_statuses", DEFAULT_ALLOWED_STATUSES)
        denied = config.get("denied_statuses", DEFAULT_DENIED_STATUSES)
        method = _method(case)
        try:
            with transaction.atomic(using=conn.alias):
                self._preconditions(conn, case.model, case.pk, context=context, user=user)
                check_write_privilege(conn, case.model, operation)
                permitted = write_allowed(
                    case.model, operation, case.pk, case.values, principal,
                    connection=conn, context=context,
                )  # fmt: skip
                outcome = probe_view(
                    self.client, conn, principal, case.url,
                    method=method, data=case.data,
                    context=context, allowed_statuses=allowed, denied_statuses=denied,
                )  # fmt: skip
                finding = compare_write(
                    outcome.allowed, permitted, url=case.url, operation=operation,
                    principal=who, method=method, view_status=outcome.status,
                    model=model, pk=case.pk,
                )  # fmt: skip
                FINDINGS.append(finding)
                RECORDS.append(finding)
        finally:
            self.client.logout()

        if finding.is_failure:
            raise ParityFailure(finding)
        return finding

    def _check_list(self, case):
        """Check one list case: compare the ids the view returns with the policy."""
        config = self.config
        context = config.get("context")
        principal = _principal(case.principal)
        meta = getattr(case.model, "_meta", None)
        model = getattr(meta, "label", None) or getattr(case.model, "__name__", str(case.model))
        who = principal_label(principal)

        conn, user = self.connection, principal.user
        allowed = config.get("allowed_statuses", DEFAULT_ALLOWED_STATUSES)
        denied = config.get("denied_statuses", DEFAULT_DENIED_STATUSES)
        method = _method(case)
        try:
            with transaction.atomic(using=conn.alias):
                self._preconditions(conn, case.model, context=context, user=user)
                visible = visible_ids(case.model, principal, connection=conn, context=context)
                outcome = probe_view_ids(
                    self.client, conn, principal, case.url,
                    method=method, data=case.data, extract_ids=_id_extractor(case.ids),
                    context=context, allowed_statuses=allowed, denied_statuses=denied,
                    next_url=case.next_url,
                )  # fmt: skip
                finding = compare_ids(
                    _normalise_ids(case.model, outcome.ids), visible, url=case.url,
                    principal=who, method=method, view_status=outcome.status, model=model,
                )  # fmt: skip
                FINDINGS.append(finding)
                RECORDS.append(finding)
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
        self._checked_tables = set()
        try:
            for case in cases:
                try:
                    findings.append(self.check(case))
                except ParityFailure as failure:
                    findings.extend(failure.findings)
                except Exception as error:  # noqa: BLE001 - any failure is reported, then the run continues
                    errors.append((case, error))
                    ERRORS.append((case, error))
                    RECORDS.append((case, error))
                    if isinstance(error, MissingGrants):
                        MISSING_GRANTS.extend(error.grants)
        finally:
            self._checked_tables = None

        if errors or any(finding.is_failure for finding in findings):
            raise ParityFailure(*(f for f in findings if f.is_failure), errors=errors)
        return findings


def pytest_addoption(parser):
    parser.addoption(
        "--rlsparity-report",
        action="store",
        default=None,
        metavar="PATH",
        help="write a JSON report of the RLS parity run to PATH",
    )


def pytest_sessionstart(session):
    FINDINGS.clear()
    ERRORS.clear()
    RECORDS.clear()
    MISSING_GRANTS.clear()


def pytest_sessionfinish(session, exitstatus):
    path = session.config.getoption("--rlsparity-report")
    if not path:
        return
    write_report(path, build_report(RECORDS, MISSING_GRANTS))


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
    option = getattr(getattr(terminalreporter, "config", None), "option", None)
    verbose = getattr(option, "verbose", 0) or 0
    for line in summary_table(RECORDS, include_ok=verbose >= 1):
        terminalreporter.write_line(line)
    for finding in FINDINGS:
        if finding.verdict == STRICTER:
            terminalreporter.write_line(finding.message)
    for case, error in ERRORS:
        terminalreporter.write_line(_error_message(case, error))


@pytest.fixture
def rlsparity(db, client):
    return ParityChecker(client, connection, getattr(settings, "RLSPARITY", {}))


@pytest.fixture
def rlsparity_api(db):
    from rlsparity.drf import api_parity_checker

    return api_parity_checker(connection, getattr(settings, "RLSPARITY", {}))
