import json
from decimal import Decimal
from uuid import UUID

from rlsparity import SCHEMA_VERSION, build_report, write_report
from rlsparity.compare import compare, compare_ids, compare_write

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
