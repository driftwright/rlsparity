"""Pytest plugin providing the ``rlsparity`` fixture."""

import re
from collections.abc import Callable, Iterable, Mapping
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
from rlsparity.labels import principal_label
from rlsparity.preconditions import (
    MissingGrants,
    check_preconditions,
    check_row_precondition,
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
USED_NAMES: list[str] = []


def _record_case_name(case: Any) -> None:
    name = getattr(case, "name", None)
    if name:
        USED_NAMES.append(name)


def _principal(principal: Any) -> Any:
    """Treat an ``AnonymousUser`` exactly like ``Principal(None)``, keeping the label."""
    if getattr(principal.user, "is_anonymous", False) is True:
        return replace(principal, user=None)
    return principal


def _method(case: Any) -> str:
    method = getattr(case, "method", "GET") or "GET"
    return method.upper() if isinstance(method, str) else "GET"


def _operation(case: Any) -> str:
    """Resolve the write operation, defaulting from the request method."""
    operation = getattr(case, "operation", None) or OPERATIONS.get(_method(case))
    if operation not in ("insert", "update", "delete"):
        raise ValueError(f"unsupported write operation {operation!r} for method {_method(case)!r}")
    return operation


def _error_message(case: Any, error: BaseException) -> str:
    """Format the two-line ERROR text used by the terminal summary."""
    return error_case_message(case, error)


def _id_extractor(ids: Any) -> Callable[[Any], list[Any]]:
    """Return a response-to-ids callable for a dotted path or a callable."""
    if callable(ids):
        return ids
    parts = ids.split(".")
    return lambda response: _walk_path(response.json(), parts)


def _walk_path(value: Any, parts: list[str]) -> list[Any]:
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


def _normalise_ids(model: Any, ids: Iterable[Any]) -> list[Any]:
    """Convert view ids to the model pk type so they compare with database values."""
    to_python = model._meta.pk.to_python
    return [to_python(value) for value in ids]


class ParityFailure(AssertionError):
    """A parity check found a failing case, or a case could not be checked."""

    def __init__(
        self,
        *findings: Finding | ListFinding | WriteFinding,
        errors: Iterable[tuple[Any, BaseException]] = (),
    ) -> None:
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

    def __init__(self, client: Any, connection: Any, config: Mapping[str, Any]) -> None:
        self.client = client
        self.connection = connection
        self.config = config
        self._checked_tables: set[tuple[Any, Any]] | None = None

    def _preconditions(
        self,
        conn: Any,
        model: Any,
        pk: Any = None,
        context: Any = None,
        user: Any = None,
    ) -> None:
        """Run the table checks at most once per table inside ``check_all``."""
        memo = self._checked_tables
        key = (conn.alias, model._meta.db_table)
        if memo is None or key not in memo:
            check_preconditions(conn, model, pk, context=context, user=user)
            if memo is not None:
                memo.add(key)
        elif pk is not None:
            check_row_precondition(conn, model, pk, context=context, user=user)

    def missing_grants(self, cases: Iterable[Any], extra_tables: Iterable[str] = ()) -> list[Grant]:
        """Return the grants the parity roles still need for these cases.

        Uses the checker's connection and executes nothing.
        """
        grants = missing_grants(self.connection, cases, extra_tables=extra_tables)
        MISSING_GRANTS.extend(grants)
        return grants

    def check(self, case: Any) -> Finding | ListFinding | WriteFinding:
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
        _record_case_name(case)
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

    def _check_write(self, case: Any) -> WriteFinding:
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

    def _check_list(self, case: Any) -> ListFinding:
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
                    follows_next=case.next_url is not None,
                )  # fmt: skip
                FINDINGS.append(finding)
                RECORDS.append(finding)
        finally:
            self.client.logout()

        if finding.is_failure:
            raise ParityFailure(finding)
        return finding

    def check_all(self, cases: Iterable[Any]) -> list[Finding | ListFinding | WriteFinding]:
        """Run every case and return their findings, raising once at the end.

        Each case gets its own savepoint. A ParityFailure records its failing
        findings; any other exception is recorded as an error for its case, and
        the run continues with the next case.
        """
        findings: list[Finding | ListFinding | WriteFinding] = []
        errors: list[tuple[Any, BaseException]] = []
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


_COLLECTION_FIXTURE = "rlsparity_collection"
_COLLECTION_KEYS = (
    "models",
    "pks",
    "ids",
    "writes",
    "ignore",
    "infer_models",
    "next_url",
    "skipped",
)
_MISSING = object()


def _default_collection() -> None:
    """Return ``None`` so the plugin collects nothing unless the user opts in."""


rlsparity_collection = pytest.fixture(name=_COLLECTION_FIXTURE)(_default_collection)


def _collection_value(spec: Any, key: str, default: Any = None) -> Any:
    if isinstance(spec, Mapping):
        return spec.get(key, default)
    return getattr(spec, key, default)


def _collection_cases(spec: Any) -> list[Any]:
    """Build cases from a user collection spec, without requesting any URL."""
    if spec is None:
        return []
    principals = _collection_value(spec, "principals")
    if not principals:
        return []
    source = _collection_value(spec, "source")
    if source is None:
        return []

    from rlsparity.discover import cases_from_paths

    kwargs = {
        key: _collection_value(spec, key)
        for key in _COLLECTION_KEYS
        if _collection_value(spec, key, _MISSING) is not _MISSING
    }
    return cases_from_paths(source, principals, **kwargs)


def _run_collection(request: Any, rlsparity_collection: Any) -> None:
    """Build the opted-in cases and run them through the declared or default checker."""
    cases = _collection_cases(rlsparity_collection)
    if not cases:
        pytest.skip("rlsparity_collection built no cases")
    checker = _collection_value(rlsparity_collection, "checker")
    if checker is None:
        checker = request.getfixturevalue("rlsparity")
    checker.check_all(cases)


def pytest_collection_modifyitems(session: pytest.Session, items: list[pytest.Item]) -> None:
    """Add one parity item when the user has overridden the collection fixture."""
    manager = getattr(session, "_fixturemanager", None)
    if manager is None:
        return
    nodes: list[Any] = [*items] or [session]
    defs = [
        fixturedef
        for node in nodes
        for fixturedef in (manager.getfixturedefs(_COLLECTION_FIXTURE, node) or ())
    ]
    if not any(fixturedef.func is not _default_collection for fixturedef in defs):
        return
    items.append(
        pytest.Function.from_parent(
            session, name="test_rlsparity_collection", callobj=_run_collection
        )
    )


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--rlsparity-report",
        action="store",
        default=None,
        metavar="PATH",
        help="write a JSON report of the RLS parity run to PATH",
    )
    parser.addoption(
        "--rlsparity-all",
        action="store_true",
        default=False,
        help=(
            "include OK cases in the end-of-run summary table; "
            "running pytest with -v also includes them"
        ),
    )
    parser.addoption(
        "--rlsparity-fail-on-stricter",
        action="store_true",
        default=False,
        help="fail the pytest run when any STRICTER case was recorded",
    )
    parser.addoption(
        "--rlsparity-fail-on-unused",
        action="store_true",
        default=False,
        help="fail the pytest run when the unused-candidate report found any candidates",
    )
    parser.addoption(
        "--rlsparity-unused",
        action="store",
        default=None,
        metavar="URLCONF",
        help="report URL-conf candidates that no checked case used, for this URL conf",
    )
    parser.addoption(
        "--rlsparity-unused-ignore",
        action="append",
        default=None,
        metavar="PREFIX",
        help="also ignore unused candidates whose route, name or view starts with PREFIX",
    )
    parser.addoption(
        "--rlsparity-unused-stubs",
        action="store_true",
        default=False,
        help="print copy-paste case stubs for unused URL-conf candidates",
    )
    parser.addini(
        "rlsparity_all",
        "include OK cases in the end-of-run rlsparity summary table",
        type="bool",
        default=False,
    )
    parser.addini(
        "rlsparity_fail_on_stricter",
        "fail the pytest run when any STRICTER case was recorded",
        type="bool",
        default=False,
    )
    parser.addini(
        "rlsparity_fail_on_unused",
        "fail the pytest run when the unused-candidate report found any candidates",
        type="bool",
        default=False,
    )
    parser.addini(
        "rlsparity_report",
        "write a JSON report of the RLS parity run to this path",
        default="",
    )
    parser.addini(
        "rlsparity_unused",
        "report unused URL-conf candidates for this URL conf",
        default="",
    )
    parser.addini(
        "rlsparity_unused_ignore",
        "extra prefixes of unused URL-conf candidates to ignore",
        type="linelist",
        default=[],
    )
    parser.addini(
        "rlsparity_unused_stubs",
        "print copy-paste case stubs for unused URL-conf candidates",
        type="bool",
        default=False,
    )


def _option(config: Any, name: str, default: Any = None) -> Any:
    """Read an option from a config object, tolerating minimal test doubles."""
    getoption = getattr(config, "getoption", None)
    if getoption is None:
        return default
    try:
        return getoption(name)
    except (KeyError, ValueError):
        return default


def _ini(config: Any, name: str, default: Any = None) -> Any:
    """Read an ini value from a config object, tolerating minimal test doubles."""
    getini = getattr(config, "getini", None)
    if getini is None:
        return default
    try:
        return getini(name)
    except (KeyError, ValueError):
        return default


def _report_path(config: Any) -> str:
    """Resolve the JSON report path, preferring the CLI option over the ini."""
    path = _option(config, "--rlsparity-report")
    if not path:
        path = _ini(config, "rlsparity_report", "")
    return path or ""


def _unused_urlconf(config: Any) -> Any:
    urlconf = _option(config, "--rlsparity-unused")
    if urlconf is None:
        urlconf = _ini(config, "rlsparity_unused", "")
    return urlconf or ""


def _prefixes(value: Any) -> tuple[str, ...]:
    if not value:
        return ()
    return (value,) if isinstance(value, str) else tuple(value)


def _unused_ignores(config: Any) -> tuple[str, ...]:
    cli = _prefixes(_option(config, "--rlsparity-unused-ignore"))
    ini = _prefixes(_ini(config, "rlsparity_unused_ignore", []))
    return cli + ini


def _used_urls() -> list[str]:
    used = [finding.url for finding in FINDINGS]
    used.extend(case.url for case, _ in ERRORS)
    used.extend(USED_NAMES)
    return used


def _unused_candidates(config: Any, urlconf: Any) -> tuple[Any, ...]:
    from rlsparity.discover import unused_paths

    return unused_paths(urlconf, _used_urls(), ignore=_unused_ignores(config))


_STUB_CONVERTER = re.compile(r"<([^>]+)>")
_STUB_PLACEHOLDER = re.compile(r"\{[^}]+\}")
_STUB_MODEL_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _unused_stubs_enabled(config: Any) -> bool:
    return bool(_option(config, "--rlsparity-unused-stubs", False)) or bool(
        _ini(config, "rlsparity_unused_stubs", False)
    )


def _stub_model(candidate: Any) -> str | None:
    from rlsparity.discover import _view_model

    try:
        model, reason = _view_model(candidate.view)
    except Exception:  # noqa: BLE001 - inference must not break the stubs
        return None
    if reason is not None:
        return None
    name = getattr(model, "__name__", None)
    if isinstance(name, str) and _STUB_MODEL_NAME.fullmatch(name):
        return name
    return None


def _stub_url(route: str) -> str:
    """Rewrite Django converters as pasteable ``{name}`` placeholders."""

    def placeholder(match: re.Match[str]) -> str:
        converter, colon, name = match.group(1).partition(":")
        return "{" + (name if colon else converter) + "}"

    return _STUB_CONVERTER.sub(placeholder, route)


def _write_method(route: str) -> str:
    """Update when the stub still has a placeholder, otherwise create."""
    return "PATCH" if _STUB_PLACEHOLDER.search(_stub_url(route)) else "POST"


def _stub_lines(candidate: Any) -> list[str]:
    name = candidate.name or "-"
    model = _stub_model(candidate)
    lines = [f"# {candidate.kind}  {name}  {candidate.view}"]
    if candidate.kind == "other":
        url = _stub_url(candidate.route)
        update = bool(_STUB_PLACEHOLDER.search(url))
        lines.extend(
            [
                "WriteCase(",
                "    principal=Principal(...),",
                f'    url="{url}",',
                "    model=...," if model is None else f"    model={model},",
                "    pk=...," if update else "    pk=None,",
                "    values=...,",
                f'    method="{_write_method(candidate.route)}",',
                "    data=...,",
                ")",
            ]
        )
        return lines
    case = "ListCase" if candidate.kind == "list" else "Case"
    lines.extend(
        [
            f"{case}(",
            "    principal=Principal(...),",
            f'    url="{_stub_url(candidate.route)}",',
            "    model=..." if model is None else f"    model={model}",
        ]
    )
    lines.append("    ids=..." if candidate.kind == "list" else "    pk=...")
    lines.append(")")
    return lines


def _writes_lines(candidates: Iterable[Any]) -> list[str]:
    """Print a small ``writes=`` mapping for the other candidates."""
    candidates = list(candidates)
    lines = ["# writes= mapping for cases_from_paths"]
    models = [
        (candidate.name or candidate.route, model)
        for candidate in candidates
        if (model := _stub_model(candidate)) is not None
    ]
    if len(models) == 1:
        key, model = models[0]
        lines.append(f'models={{"{key}": {model}}}')
    elif models:
        lines.append("models={")
        lines.extend(f'    "{key}": {model},' for key, model in models)
        lines.append("}")
    lines.append("writes={")
    for candidate in candidates:
        key = candidate.name or candidate.route
        method = _write_method(candidate.route)
        lines.append(f'    "{key}": {{"method": "{method}", "values": ...}},')
    lines.append("}")
    return lines


def _write_unused(terminalreporter: Any, config: Any, urlconf: Any) -> None:
    try:
        candidates = _unused_candidates(config, urlconf)
    except Exception as error:  # noqa: BLE001 - a bad URL conf must not break pytest
        terminalreporter.write_line(f"rlsparity: could not load URL conf {urlconf!r}: {error}")
        return

    width = max((len(candidate.route) for candidate in candidates), default=0)
    name_width = max((len(candidate.name or "-") for candidate in candidates), default=0)
    terminalreporter.write_line(f"Unused URL-conf candidates ({len(candidates)}):")
    for candidate in candidates:
        name = candidate.name or "-"
        terminalreporter.write_line(
            f"  {candidate.kind:<7} {candidate.route:<{width}}   "
            f"{name:<{name_width}}   {candidate.view}"
        )

    if not candidates or not _unused_stubs_enabled(config):
        return
    terminalreporter.write_line("Unused case stubs:")
    for index, candidate in enumerate(candidates):
        if index:
            terminalreporter.write_line("")
        for line in _stub_lines(candidate):
            terminalreporter.write_line(line)
    others = [candidate for candidate in candidates if candidate.kind == "other"]
    if others:
        terminalreporter.write_line("")
        for line in _writes_lines(others):
            terminalreporter.write_line(line)


def pytest_sessionstart(session: pytest.Session) -> None:
    FINDINGS.clear()
    ERRORS.clear()
    RECORDS.clear()
    MISSING_GRANTS.clear()
    USED_NAMES.clear()


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    config = getattr(session, "config", None)
    path = _report_path(config)
    if path:
        unused = None
        urlconf = _unused_urlconf(config)
        if urlconf:
            try:
                unused = _unused_candidates(config, urlconf)
            except Exception:  # noqa: BLE001 - a bad URL conf must not break the report
                unused = None
        write_report(path, build_report(RECORDS, MISSING_GRANTS, unused=unused))

    fail_on_stricter = _option(config, "--rlsparity-fail-on-stricter", False) or _ini(
        config, "rlsparity_fail_on_stricter", False
    )
    current = getattr(session, "exitstatus", exitstatus)
    if (
        fail_on_stricter
        and current == 0
        and any(finding.verdict == STRICTER for finding in FINDINGS)
    ):
        session.exitstatus = pytest.ExitCode.TESTS_FAILED

    fail_on_unused = _option(config, "--rlsparity-fail-on-unused", False) or _ini(
        config, "rlsparity_fail_on_unused", False
    )
    if fail_on_unused and current == 0:
        urlconf = _unused_urlconf(config)
        if urlconf:
            try:
                unused = _unused_candidates(config, urlconf)
            except Exception:  # noqa: BLE001 - a bad URL conf must not fail the run
                unused = None
            if unused:
                session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_terminal_summary(terminalreporter: Any) -> None:
    config = getattr(terminalreporter, "config", None)
    unused_urlconf = _unused_urlconf(config)
    if not FINDINGS and not ERRORS:
        if unused_urlconf:
            terminalreporter.write_sep("=", "rlsparity")
            _write_unused(terminalreporter, config, unused_urlconf)
        return

    gaps = sum(finding.verdict == GAP for finding in FINDINGS)
    stricter = sum(finding.verdict == STRICTER for finding in FINDINGS)
    ok = sum(finding.verdict == OK for finding in FINDINGS)
    total = len(FINDINGS) + len(ERRORS)
    terminalreporter.write_sep("=", "rlsparity")
    terminalreporter.write_line(
        f"{total} cases checked: {gaps} gap, {stricter} stricter, {ok} ok, {len(ERRORS)} errored"
    )
    option = getattr(config, "option", None)
    verbose = getattr(option, "verbose", 0) or 0
    all_cases = bool(_option(config, "--rlsparity-all", False))
    ini_all = bool(_ini(config, "rlsparity_all", False))
    for line in summary_table(RECORDS, include_ok=verbose >= 1 or all_cases or ini_all):
        terminalreporter.write_line(line)
    for finding in FINDINGS:
        if finding.verdict == STRICTER:
            terminalreporter.write_line(finding.message)
    for case, error in ERRORS:
        terminalreporter.write_line(_error_message(case, error))
    path = _report_path(config)
    if path:
        terminalreporter.write_line(f"JSON report written to {path}")
    if unused_urlconf:
        _write_unused(terminalreporter, config, unused_urlconf)


@pytest.fixture
def rlsparity(db: Any, client: Any) -> ParityChecker:
    return ParityChecker(client, connection, getattr(settings, "RLSPARITY", {}))


@pytest.fixture
def rlsparity_api(db: Any) -> Any:
    from rlsparity.drf import api_parity_checker

    return api_parity_checker(connection, getattr(settings, "RLSPARITY", {}))
