"""Build and write the machine-readable parity report."""

import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any, TypedDict

from rlsparity.compare import GAP, OK, STRICTER, Finding
from rlsparity.grants import Grant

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
    view_ids: list[JSONScalar]
    visible_ids: list[JSONScalar]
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


Record = Finding | tuple[Any, BaseException]


def _json_scalar(value):
    return value if value is None or isinstance(value, (str, int, float, bool)) else str(value)


def _detail_case(finding):
    return {
        "kind": "detail",
        "verdict": finding.verdict,
        "method": finding.method,
        "url": finding.url,
        "principal": finding.principal,
        "model": finding.model,
        "view_status": finding.view_status,
        "message": finding.message,
        "pk": _json_scalar(finding.pk),
        "view_allowed": finding.view_allowed,
        "row_visible": finding.row_visible,
    }


def _grant_dict(grant):
    fields = {name: getattr(grant, name) for name in ("role", "privilege", "kind", "name")}
    return {**fields, "sql": grant.sql}


def build_report(records: Iterable[Record], grants: Iterable[Grant] = ()) -> ReportDict:
    """Build a JSON-serialisable report from one ordered run of findings and errors."""
    cases = [_detail_case(record) for record in records]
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
        "missing_grants": [_grant_dict(grant) for grant in grants],
    }


def write_report(path: str | Path, report: ReportDict) -> None:
    """Write the report as indented UTF-8 JSON, creating parent directories."""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
