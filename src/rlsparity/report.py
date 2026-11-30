"""Build and write the machine-readable parity report."""

import json
from collections.abc import Iterable
from dataclasses import replace
from pathlib import Path
from typing import Any, TypedDict, cast

from rlsparity.compare import GAP, OK, STRICTER, Finding, ListFinding, WriteFinding
from rlsparity.grants import Grant, order_grants
from rlsparity.labels import principal_label

SCHEMA_VERSION = 1

JSONScalar = str | int | float | bool | None


class ErrorDict(TypedDict):
    type: str
    message: str


class SummaryDict(TypedDict):
    cases: int
    gap: int
    stricter: int
    ok: int
    errored: int


class CaseDict(TypedDict, total=False):
    kind: str
    verdict: str
    method: str
    url: str
    principal: str
    model: str
    view_status: int | None
    message: str
    operation: str | None
    pk: JSONScalar
    view_allowed: bool | None
    row_visible: bool | None
    view_ids: list[JSONScalar] | None
    visible_ids: list[JSONScalar] | None
    leaked: list[JSONScalar] | None
    omitted: list[JSONScalar] | None
    error: ErrorDict


class MismatchDict(TypedDict):
    index: int
    verdict: str
    message: str


class MissingGrantDict(TypedDict):
    role: str
    privilege: str
    kind: str
    name: str
    sql: str


class UnusedDict(TypedDict):
    route: str
    name: str | None
    kind: str
    view: str


class ReportDict(TypedDict):
    version: int
    summary: SummaryDict
    cases: list[CaseDict]
    mismatches: list[MismatchDict]
    missing_grants: list[MissingGrantDict]


Record = Finding | ListFinding | WriteFinding | tuple[Any, BaseException]


def _error_principal(principal: Any) -> Any:
    """Treat an ``AnonymousUser`` exactly like ``Principal(None)``, keeping the label."""
    if getattr(getattr(principal, "user", None), "is_anonymous", False) is True:
        return replace(principal, user=None)
    return principal


def _method(case: Any) -> str:
    method = getattr(case, "method", "GET") or "GET"
    return method.upper() if isinstance(method, str) else "GET"


def _model_label(case: Any) -> str:
    meta = getattr(case.model, "_meta", None)
    return cast(
        str,
        getattr(meta, "label", None) or getattr(case.model, "__name__", str(case.model)),
    )


TABLE_HEADER = ("RESULT", "KIND", "METHOD", "URL", "PRINCIPAL", "VIEW", "POLICY")
MAX_CELL = 60
TRUNCATED_CELL = 57
OPERATIONS = {"POST": "insert", "PUT": "update", "PATCH": "update", "DELETE": "delete"}


def _truncate_cell(value: str) -> str:
    return value if len(value) <= MAX_CELL else value[:TRUNCATED_CELL] + "..."


def _table_method(value: object) -> str:
    return value.upper() if isinstance(value, str) and value else "-"


def _allowed(value: bool, status: int | None) -> str:
    text = "allowed" if value else "denied"
    return f"{text} ({status})" if status is not None else text


def _finding_kind(record: Finding | ListFinding | WriteFinding) -> str:
    if isinstance(record, WriteFinding):
        return "write"
    if isinstance(record, ListFinding):
        return "list"
    return "detail"


def _write_operation(value: object) -> str:
    operation = getattr(value, "operation", None)
    if operation:
        return str(operation)
    return OPERATIONS.get(_table_method(getattr(value, "method", None)), "-")


def _outcome(record: Finding | ListFinding | WriteFinding) -> tuple[str, str]:
    if isinstance(record, WriteFinding):
        return (
            _allowed(record.view_allowed, record.view_status),
            "allowed" if record.policy_allowed else "denied",
        )
    if isinstance(record, ListFinding):
        return _ids(len(record.view_ids)), _ids(len(record.visible_ids))
    return (
        _allowed(record.view_allowed, record.view_status),
        "visible" if record.row_visible else "hidden",
    )


def _ids(count: int) -> str:
    return f"{count} id" if count == 1 else f"{count} ids"


def _table_cells(record: Record) -> list[str]:
    if isinstance(record, tuple):
        case, _error = record
        kind = _case_kind(case)
        principal = getattr(case, "principal", None)
        label = "-" if principal is None else principal_label(_error_principal(principal))
        view = policy = "-"
        result = "ERROR"
        method = getattr(case, "method", None)
        url = str(getattr(case, "url", ""))
        operation = _write_operation(case)
    else:
        kind = _finding_kind(record)
        label = record.principal or "-"
        view, policy = _outcome(record)
        result = record.verdict
        method = record.method
        url = record.url
        operation = _write_operation(record)
    if kind == "write":
        kind = f"write:{operation}"
    return [result, kind, _table_method(method), url, label, view, policy]


def summary_table(records: Iterable[Record], *, include_ok: bool = False) -> list[str]:
    """Render the terminal summary table; OK rows only appear when requested."""
    rows = []
    for record in records:
        cells = [_truncate_cell(cell) for cell in _table_cells(record)]
        if not include_ok and cells[0] == OK:
            continue
        rows.append(cells)
    if not rows:
        return []

    table = [list(TABLE_HEADER), *rows]
    widths = [max(len(row[column]) for row in table) for column in range(len(TABLE_HEADER))]
    return [
        "  ".join(cell.ljust(widths[index]) for index, cell in enumerate(row)).rstrip()
        for row in table
    ]


def error_case_message(case: Any, error: BaseException) -> str:
    """Format the two-line ERROR text shared by the terminal summary and the report."""
    label = principal_label(_error_principal(case.principal))
    return f"ERROR  {_method(case)} {case.url}  as {label}\n       {type(error).__name__}: {error}"


def _case_kind(case: Any) -> str:
    if hasattr(case, "operation"):
        return "write"
    if hasattr(case, "ids"):
        return "list"
    return "detail"


def _json_scalar(value: Any) -> JSONScalar:
    return value if value is None or isinstance(value, (str, int, float, bool)) else str(value)


def _json_scalars(values: Iterable[Any]) -> list[JSONScalar]:
    return [_json_scalar(value) for value in values]


def _common_case(kind: str, finding: Finding | ListFinding | WriteFinding) -> dict[str, Any]:
    return {
        "kind": kind,
        "verdict": finding.verdict,
        "method": finding.method,
        "url": finding.url,
        "principal": finding.principal,
        "model": finding.model,
        "view_status": finding.view_status,
        "message": finding.message,
    }


def _detail_case(finding: Finding) -> dict[str, Any]:
    return {
        **_common_case("detail", finding),
        "pk": _json_scalar(finding.pk),
        "view_allowed": finding.view_allowed,
        "row_visible": finding.row_visible,
    }


def _list_case(finding: ListFinding) -> dict[str, Any]:
    return {
        **_common_case("list", finding),
        "view_ids": _json_scalars(finding.view_ids),
        "visible_ids": _json_scalars(finding.visible_ids),
        "leaked": _json_scalars(finding.leaked),
        "omitted": _json_scalars(finding.omitted),
    }


def _write_case(finding: WriteFinding) -> dict[str, Any]:
    return {
        **_common_case("write", finding),
        "operation": finding.operation,
        "pk": _json_scalar(finding.pk),
        "view_allowed": finding.view_allowed,
        "row_visible": finding.policy_allowed,
    }


def _error_case(case: Any, error: BaseException) -> dict[str, Any]:
    kind = _case_kind(case)
    common = {
        "kind": kind,
        "verdict": "ERROR",
        "method": _method(case),
        "url": case.url,
        "principal": principal_label(_error_principal(case.principal)),
        "model": _model_label(case),
        "view_status": None,
        "message": error_case_message(case, error),
    }
    if kind == "write":
        body = {
            "operation": getattr(case, "operation", None),
            "pk": _json_scalar(getattr(case, "pk", None)),
            "view_allowed": None,
            "row_visible": None,
        }
    elif kind == "list":
        body = {"view_ids": None, "visible_ids": None, "leaked": None, "omitted": None}
    else:
        body = {
            "pk": _json_scalar(getattr(case, "pk", None)),
            "view_allowed": None,
            "row_visible": None,
        }
    return {**common, **body, "error": {"type": type(error).__name__, "message": str(error)}}


def _case(record: Record) -> dict[str, Any]:
    if isinstance(record, tuple):
        return _error_case(*record)
    if isinstance(record, ListFinding):
        return _list_case(record)
    if isinstance(record, WriteFinding):
        return _write_case(record)
    return _detail_case(record)


def _grant_dict(grant: Grant) -> dict[str, Any]:
    fields = {name: getattr(grant, name) for name in ("role", "privilege", "kind", "name")}
    return {**fields, "sql": grant.sql}


def _unused_dict(candidate: Any) -> UnusedDict:
    return {
        "route": candidate.route,
        "name": candidate.name,
        "kind": candidate.kind,
        "view": candidate.view,
    }


def build_report(
    records: Iterable[Record],
    grants: Iterable[Grant] = (),
    unused: Iterable[Any] | None = None,
) -> ReportDict:
    """Build a JSON-serialisable report from one ordered run of findings and errors.

    ``unused`` is omitted entirely when it is ``None``; pass a list (even an
    empty one) to include the opt-in unused-candidate key.
    """
    cases = [_case(record) for record in records]
    verdicts = [case["verdict"] for case in cases]
    report: dict[str, Any] = {
        "version": SCHEMA_VERSION,
        "summary": {
            "cases": len(cases),
            "gap": verdicts.count(GAP),
            "stricter": verdicts.count(STRICTER),
            "ok": verdicts.count(OK),
            "errored": verdicts.count("ERROR"),
        },
        "cases": cases,
        "mismatches": [
            {"index": index, "verdict": case["verdict"], "message": case["message"]}
            for index, case in enumerate(cases)
            if case["verdict"] in (GAP, STRICTER)
        ],
        "missing_grants": [_grant_dict(grant) for grant in order_grants(grants)],
    }
    if unused is not None:
        report["unused"] = [_unused_dict(candidate) for candidate in unused]
    return cast(ReportDict, report)


def write_report(path: str | Path, report: ReportDict) -> None:
    """Write the report as indented UTF-8 JSON, creating parent directories."""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
