import json
from uuid import UUID

from rlsparity import SCHEMA_VERSION, build_report, write_report
from rlsparity.compare import compare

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
