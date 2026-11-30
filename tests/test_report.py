import json
from decimal import Decimal
from types import SimpleNamespace
from uuid import UUID

from django.contrib.auth.models import AnonymousUser

from rlsparity import SCHEMA_VERSION, Grant, Principal, build_report, write_report
from rlsparity.compare import compare, compare_ids, compare_write
from rlsparity.grants import order_grants
from rlsparity.plugin import (
    FINDINGS,
    RECORDS,
    _error_message,
    pytest_terminal_summary,
)
from rlsparity.report import summary_table

GAP_MESSAGE = (
    "GAP  GET /a/1/  as bob\n"
    "     view returned 200 with RLS bypassed; policy hides m.Note.1 from bob under RLS"
)


def test_build_report_records_detail_cases_in_order():
    records = [
        compare(
            True, False, url="/a/1/", principal="bob", method="GET",
            view_status=200, model="m.Note", pk=1,
        ),
        compare(
            True, True, url="/b/", principal="bob", method="GET",
            view_status=200, model="m.Note", pk=3,
        ),
    ]  # fmt: skip

    assert build_report(records) == {
        "version": 1,
        "summary": {"cases": 2, "gap": 1, "stricter": 0, "ok": 1, "errored": 0},
        "cases": [
            {
                "kind": "detail",
                "verdict": "GAP",
                "method": "GET",
                "url": "/a/1/",
                "principal": "bob",
                "model": "m.Note",
                "view_status": 200,
                "message": GAP_MESSAGE,
                "pk": 1,
                "view_allowed": True,
                "row_visible": False,
            },
            {
                "kind": "detail",
                "verdict": "OK",
                "method": "GET",
                "url": "/b/",
                "principal": "bob",
                "model": "m.Note",
                "view_status": 200,
                "message": "",
                "pk": 3,
                "view_allowed": True,
                "row_visible": True,
            },
        ],
        "mismatches": [{"index": 0, "verdict": "GAP", "message": GAP_MESSAGE}],
        "missing_grants": [],
    }


def test_mismatches_point_at_the_case_positions():
    report = build_report(
        [
            compare(True, True, url="/ok/", pk=1),
            compare(False, True, url="/stricter/", principal="alice", method="GET", pk=2),
            compare(True, False, url="/gap/", principal="bob", method="GET", pk=3),
        ]
    )

    assert report["summary"] == {"cases": 3, "gap": 1, "stricter": 1, "ok": 1, "errored": 0}
    assert [(item["index"], item["verdict"]) for item in report["mismatches"]] == [
        (1, "STRICTER"),
        (2, "GAP"),
    ]


def test_a_uuid_pk_is_written_as_a_string():
    pk = UUID("12345678-1234-5678-1234-567812345678")
    report = build_report([compare(True, False, url="/a/1/", pk=pk)])

    assert report["cases"][0]["pk"] == str(pk)


LIST_GAP_MESSAGE = (
    "GAP  GET /notes/leaky/  as bob\n"
    "     view returned 200 with RLS bypassed; leaked ids [2] from model "
    "notes.Note to bob under RLS"
)


def test_build_report_records_list_cases():
    report = build_report(
        [
            compare_ids(
                [1, 2], [1], url="/notes/leaky/", principal="bob", method="GET",
                view_status=200, model="notes.Note",
            ),
            compare_ids(
                [3], [3], url="/notes/own/", principal="bob", method="GET",
                view_status=200, model="notes.Note",
            ),
        ]
    )  # fmt: skip

    assert report["summary"] == {"cases": 2, "gap": 1, "stricter": 0, "ok": 1, "errored": 0}
    assert report["cases"] == [
        {
            "kind": "list",
            "verdict": "GAP",
            "method": "GET",
            "url": "/notes/leaky/",
            "principal": "bob",
            "model": "notes.Note",
            "view_status": 200,
            "message": LIST_GAP_MESSAGE,
            "view_ids": [1, 2],
            "visible_ids": [1],
            "leaked": [2],
            "omitted": [],
        },
        {
            "kind": "list",
            "verdict": "OK",
            "method": "GET",
            "url": "/notes/own/",
            "principal": "bob",
            "model": "notes.Note",
            "view_status": 200,
            "message": "",
            "view_ids": [3],
            "visible_ids": [3],
            "leaked": [],
            "omitted": [],
        },
    ]


WRITE_GAP_MESSAGE = (
    "GAP  PATCH /notes/1/update/  as bob\n"
    "     view returned 204 with RLS bypassed; policy rejects the update of "
    "notes.Note.1 for bob under RLS"
)


def test_build_report_records_write_cases():
    report = build_report(
        [
            compare_write(
                True, False, url="/notes/1/update/", operation="update",
                principal="bob", method="PATCH", view_status=204,
                model="notes.Note", pk=1,
            )
        ]
    )  # fmt: skip

    assert report["cases"] == [
        {
            "kind": "write",
            "verdict": "GAP",
            "method": "PATCH",
            "url": "/notes/1/update/",
            "principal": "bob",
            "model": "notes.Note",
            "view_status": 204,
            "message": WRITE_GAP_MESSAGE,
            "operation": "update",
            "pk": 1,
            "view_allowed": True,
            "row_visible": False,
        }
    ]
    assert report["mismatches"] == [{"index": 0, "verdict": "GAP", "message": WRITE_GAP_MESSAGE}]


def test_non_json_ids_are_written_as_strings():
    pk = Decimal("1.50")
    first = UUID("12345678-1234-5678-1234-567812345678")
    second = UUID("87654321-4321-8765-4321-876543218765")

    report = build_report(
        [
            compare(True, False, url="/decimal/", pk=pk),
            compare_ids([second, first], [], url="/ids/"),
        ]
    )

    assert report["cases"][0]["pk"] == "1.50"
    assert report["cases"][1]["view_ids"] == [str(first), str(second)]


def test_irrelevant_keys_are_omitted_not_null_filled():
    detail, listing = build_report(
        [compare(True, True, url="/detail/", pk=7), compare_ids([1], [1], url="/list/")]
    )["cases"]

    assert "view_ids" not in detail
    assert "operation" not in detail
    assert "pk" not in listing
    assert "view_allowed" not in listing


def test_write_report_creates_directories_and_writes_stable_json(tmp_path):
    report = build_report(
        [
            compare(
                True, True, url="/café/", principal="zoë", method="GET", pk=1,
            )
        ]
    )  # fmt: skip
    path = tmp_path / "nested" / "report.json"

    write_report(path, report)

    text = path.read_text(encoding="utf-8")
    assert text.startswith('{\n  "version": 1,\n  "summary": {')
    assert text.endswith("}\n")
    assert not text.endswith("\n\n")
    positions = [
        text.index(f'"{key}"')
        for key in ("version", "summary", "cases", "mismatches", "missing_grants")
    ]
    assert positions == sorted(positions)
    assert "zoë" in text
    assert json.loads(text) == report


def test_report_api_is_exported():
    import rlsparity

    assert SCHEMA_VERSION == 1
    assert rlsparity.build_report is build_report
    assert rlsparity.write_report is write_report
    for name in ("SCHEMA_VERSION", "build_report", "write_report"):
        assert name in rlsparity.__all__


def error_case(**overrides):
    values = {
        "url": "/notes/999/",
        "model": "notes.Note",
        "pk": 999,
        "principal": Principal(None, label="bob"),
        "method": "GET",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_build_report_keeps_errors_in_checked_order():
    report = build_report(
        [
            compare(True, True, url="/ok/", pk=1),
            (error_case(), RuntimeError("row 999 is not visible")),
            compare(True, True, url="/ok/", pk=2),
        ]
    )

    assert [case["verdict"] for case in report["cases"]] == ["OK", "ERROR", "OK"]
    assert report["cases"][1] == {
        "kind": "detail",
        "verdict": "ERROR",
        "method": "GET",
        "url": "/notes/999/",
        "principal": "bob",
        "model": "notes.Note",
        "view_status": None,
        "message": ("ERROR  GET /notes/999/  as bob\n       RuntimeError: row 999 is not visible"),
        "pk": 999,
        "view_allowed": None,
        "row_visible": None,
        "error": {"type": "RuntimeError", "message": "row 999 is not visible"},
    }
    assert report["summary"] == {"cases": 3, "gap": 0, "stricter": 0, "ok": 2, "errored": 1}
    assert report["mismatches"] == []


def test_an_error_uses_the_terminal_message_and_keeps_nulls_for_uncomputed_fields():
    case = error_case()
    error = RuntimeError("row 999 is not visible")

    case_dict = build_report([(case, error)])["cases"][0]

    assert case_dict["message"] == (
        "ERROR  GET /notes/999/  as bob\n       RuntimeError: row 999 is not visible"
    )
    assert case_dict["message"] == _error_message(case, error)
    assert case_dict["view_status"] is None
    assert case_dict["view_allowed"] is None
    assert case_dict["row_visible"] is None


def test_error_kinds_are_detected_from_the_case():
    from rlsparity import ListCase, WriteCase

    write = WriteCase(
        principal=Principal(None, label="bob"),
        url="/w/1/",
        model="notes.Note",
        pk=1,
        method="POST",
    )
    listing = ListCase(
        principal=Principal(None, label="bob"),
        url="/l/",
        model="notes.Note",
        ids="results.*.id",
    )

    write_dict, list_dict = build_report(
        [(write, ValueError("bad operation")), (listing, ValueError("broken"))]
    )["cases"]

    assert write_dict["kind"] == "write"
    assert write_dict["operation"] is None
    assert write_dict["pk"] == 1
    assert write_dict["view_allowed"] is None
    assert write_dict["row_visible"] is None
    assert write_dict["error"] == {"type": "ValueError", "message": "bad operation"}
    assert list_dict["kind"] == "list"
    assert list_dict["view_ids"] is None
    assert list_dict["visible_ids"] is None
    assert list_dict["leaked"] is None
    assert list_dict["omitted"] is None


def test_an_anonymous_principal_keeps_its_label_in_an_error():
    labelled = error_case(principal=Principal(AnonymousUser(), label="anon"))
    unlabelled = error_case(principal=Principal(AnonymousUser()))

    labelled_dict, unlabelled_dict = build_report(
        [(labelled, RuntimeError("boom")), (unlabelled, RuntimeError("boom"))]
    )["cases"]

    assert labelled_dict["principal"] == "anon"
    assert unlabelled_dict["principal"] == "anonymous"


def test_summary_table_renders_and_aligns_rows():
    gap = compare(
        True, False, url="/notes/1/", principal="bob", method="GET",
        view_status=200, model="notes.Note", pk=1,
    )  # fmt: skip
    stricter = compare_ids(
        [1], [1, 2], url="/notes/", principal="alice", method="GET",
        view_status=200, model="notes.Note",
    )  # fmt: skip

    assert summary_table([gap, stricter]) == [
        "RESULT    KIND    METHOD  URL        PRINCIPAL  VIEW           POLICY",
        "GAP       detail  GET     /notes/1/  bob        allowed (200)  hidden",
        "STRICTER  list    GET     /notes/    alice      1 id           2 ids",
    ]


def test_summary_table_uses_the_right_id_word():
    cases = [([1], [1], "1 id  1 id"), ([], [], "0 ids  0 ids"), ([1, 2], [1], "2 ids  1 id")]
    for view_ids, visible_ids, expected in cases:
        finding = compare_ids(view_ids, visible_ids, url="/notes/", principal="alice", method="GET")
        assert summary_table([finding], include_ok=True)[1].endswith(expected)


def test_summary_table_omits_ok_rows_unless_requested():
    finding = compare_write(
        True, True, url="/notes/1/", operation="update", principal="bob",
        method="PATCH", view_status=204, model="notes.Note", pk=1,
    )  # fmt: skip

    assert summary_table([finding]) == []
    line = summary_table([finding], include_ok=True)[1]
    assert line.startswith("OK      write:update  PATCH   /notes/1/")
    assert line.endswith("allowed (204)  allowed")


def test_summary_table_renders_an_error_record():
    case = error_case()
    lines = summary_table([(case, RuntimeError("row 999 is not visible"))])
    assert len(lines) == 2
    assert lines[1].split() == ["ERROR", "detail", "GET", "/notes/999/", "bob", "-", "-"]


def test_summary_table_is_empty_without_rows():
    assert summary_table([]) == []
    assert summary_table([compare(True, True, url="/ok/")]) == []


def test_summary_table_truncates_long_cells():
    url = "/" + "a" * 80
    gap = compare(True, False, url=url, principal="bob", method="GET")

    lines = summary_table([gap])

    assert url[:57] + "..." in lines[1]
    assert url not in lines[1]


class Reporter:
    def __init__(self, config=None):
        self.lines = []
        self.config = config

    def write_sep(self, sep, title):
        self.lines.append(title)

    def write_line(self, line):
        self.lines.append(line)


def summary_lines(*findings, config=None):
    FINDINGS.extend(findings)
    RECORDS.extend(findings)
    try:
        reporter = Reporter(config)
        pytest_terminal_summary(reporter)
        return reporter.lines
    finally:
        FINDINGS.clear()
        RECORDS.clear()


def test_summary_prints_the_table_after_the_count_line():
    lines = summary_lines(
        compare(
            True, False, url="/gap/", method="GET", principal="bob",
            view_status=200, model="m.Note", pk=1,
        )
    )  # fmt: skip
    assert lines[0] == "rlsparity"
    assert lines[1] == "1 cases checked: 1 gap, 0 stricter, 0 ok, 0 errored"
    assert lines[2].split() == ["RESULT", "KIND", "METHOD", "URL", "PRINCIPAL", "VIEW", "POLICY"]
    assert lines[3].startswith("GAP")


def test_summary_prints_no_table_for_only_ok_records():
    lines = summary_lines(compare(True, True, url="/ok/"))
    assert lines == ["rlsparity", "1 cases checked: 0 gap, 0 stricter, 1 ok, 0 errored"]


def test_summary_omits_ok_rows_from_a_mixed_run_without_verbose_or_flag():
    lines = summary_lines(
        compare(True, False, url="/gap/", principal="bob", method="GET", pk=1),
        compare(True, True, url="/ok/", principal="bob", method="GET", pk=2),
    )

    assert any(line.startswith("GAP") for line in lines[2:])
    assert not any(line.startswith("OK") for line in lines[2:])


def test_summary_includes_ok_rows_with_rlsparity_all():
    config = SimpleNamespace(
        option=SimpleNamespace(verbose=0),
        getoption=lambda name: name == "--rlsparity-all",
    )

    lines = summary_lines(compare(True, True, url="/ok/"), config=config)

    assert any(line.startswith("OK") for line in lines[2:])


def test_order_grants_deduplicates_and_sorts():
    schema = Grant("rlsparity_enforced", "USAGE", "schema", "public")
    enforced = Grant("rlsparity_enforced", "SELECT", "table", "notes_note")
    bypass = Grant("rlsparity_bypass", "SELECT", "table", "notes_note")

    assert order_grants([bypass, enforced, schema, enforced]) == [schema, enforced, bypass]


def test_build_report_lists_deduplicated_missing_grants():
    schema = Grant("rlsparity_enforced", "USAGE", "schema", "public")
    enforced = Grant("rlsparity_enforced", "SELECT", "table", "notes_note")
    bypass = Grant("rlsparity_bypass", "SELECT", "table", "notes_note")

    report = build_report([], [bypass, enforced, schema, enforced])

    assert report["missing_grants"] == [
        {
            "role": "rlsparity_enforced",
            "privilege": "USAGE",
            "kind": "schema",
            "name": "public",
            "sql": 'GRANT USAGE ON SCHEMA "public" TO "rlsparity_enforced"',
        },
        {
            "role": "rlsparity_enforced",
            "privilege": "SELECT",
            "kind": "table",
            "name": "notes_note",
            "sql": 'GRANT SELECT ON "notes_note" TO "rlsparity_enforced"',
        },
        {
            "role": "rlsparity_bypass",
            "privilege": "SELECT",
            "kind": "table",
            "name": "notes_note",
            "sql": 'GRANT SELECT ON "notes_note" TO "rlsparity_bypass"',
        },
    ]
