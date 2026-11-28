"""Build and write the machine-readable parity report."""

import json
from collections.abc import Iterable
from dataclasses import replace
from pathlib import Path
from typing import Any, TypedDict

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


class ReportDict(TypedDict):
    version: int
    summary: SummaryDict
    cases: list[CaseDict]
    mismatches: list[MismatchDict]
    missing_grants: list[MissingGrantDict]


Record = Finding | ListFinding | WriteFinding | tuple[Any, BaseException]


def _error_principal(principal):
    """Treat an ``AnonymousUser`` exactly like ``Principal(None)``, keeping the label."""
    if getattr(getattr(principal, "user", None), "is_anonymous", False) is True:
        return replace(principal, user=None)
    return principal


def _method(case):
    method = getattr(case, "method", "GET") or "GET"
    return method.upper() if isinstance(method, str) else "GET"


def _model_label(case):
    meta = getattr(case.model, "_meta", None)
    return getattr(meta, "label", None) or getattr(case.model, "__name__", str(case.model))


def error_case_message(case, error):
    """Format the two-line ERROR text shared by the terminal summary and the report."""
    label = principal_label(_error_principal(case.principal))
    return f"ERROR  {_method(case)} {case.url}  as {label}\n       {type(error).__name__}: {error}"


def _case_kind(case):
    if hasattr(case, "operation"):
        return "write"
    if hasattr(case, "ids"):
        return "list"
    return "detail"


def _json_scalar(value):
    return value if value is None or isinstance(value, (str, int, float, bool)) else str(value)


def _json_scalars(values):
    return [_json_scalar(value) for value in values]


def _common_case(kind, finding):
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


def _detail_case(finding):
    return {
        **_common_case("detail", finding),
        "pk": _json_scalar(finding.pk),
        "view_allowed": finding.view_allowed,
        "row_visible": finding.row_visible,
    }


def _list_case(finding):
    return {
        **_common_case("list", finding),
        "view_ids": _json_scalars(finding.view_ids),
        "visible_ids": _json_scalars(finding.visible_ids),
        "leaked": _json_scalars(finding.leaked),
        "omitted": _json_scalars(finding.omitted),
    }


def _write_case(finding):
    return {
        **_common_case("write", finding),
        "operation": finding.operation,
        "pk": _json_scalar(finding.pk),
        "view_allowed": finding.view_allowed,
        "row_visible": finding.policy_allowed,
    }


def _error_case(case, error):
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


def _case(record):
    if isinstance(record, tuple):
        return _error_case(*record)
    if isinstance(record, ListFinding):
        return _list_case(record)
    if isinstance(record, WriteFinding):
        return _write_case(record)
    return _detail_case(record)


def _grant_dict(grant):
    fields = {name: getattr(grant, name) for name in ("role", "privilege", "kind", "name")}
    return {**fields, "sql": grant.sql}


def build_report(records: Iterable[Record], grants: Iterable[Grant] = ()) -> ReportDict:
    """Build a JSON-serialisable report from one ordered run of findings and errors."""
    cases = [_case(record) for record in records]
    verdicts = [case["verdict"] for case in cases]
    return {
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


def write_report(path: str | Path, report: ReportDict) -> None:
    """Write the report as indented UTF-8 JSON, creating parent directories."""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
