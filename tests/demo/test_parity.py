"""End-to-end parity checks for a deliberately leaky and a correct note view."""

import pytest
from django.db import connection
from psycopg import sql
from tests.demo.models import Note

from rlsparity import (
    BYPASS_ROLE,
    ENFORCED_ROLE,
    Case,
    ListCase,
    ParityFailure,
    Principal,
    RoleMissingWriteGrant,
    WriteCase,
    build_report,
)
from rlsparity.plugin import RECORDS


def test_leaky_view_is_reported_as_a_gap(demo, checked):
    url = f"/notes/{demo.note_pk}/leaky/"
    with pytest.raises(ParityFailure) as info:
        checked.check(
            Case(principal=Principal(demo.bob, label="bob"), url=url, model=Note, pk=demo.note_pk)
        )

    message = str(info.value)
    assert "GAP" in message
    assert url in message
    assert "bob" in message


def test_correct_view_matches_the_policy(demo, checked):
    finding = checked.check(
        Case(
            principal=Principal(demo.bob, label="bob"),
            url=f"/notes/{demo.note_pk}/correct/",
            model=Note,
            pk=demo.note_pk,
        )
    )

    assert finding.verdict == "OK"


def test_correct_view_allows_the_owner(demo, checked):
    # Alice owns the note, so the policy must make it visible to her. If the
    # configured context were not applied, the policy would hide the row while
    # the correct view still allows the owner, and check would raise a GAP.
    finding = checked.check(
        Case(
            principal=Principal(demo.alice, label="alice"),
            url=f"/notes/{demo.note_pk}/correct/",
            model=Note,
            pk=demo.note_pk,
        )
    )

    assert finding.verdict == "OK"
    assert finding.row_visible is True


def test_leaky_list_is_a_gap_naming_the_ids(demo, checked):
    url = "/notes/leaky/"
    with pytest.raises(ParityFailure) as info:
        checked.check(
            ListCase(
                principal=Principal(demo.bob, label="bob"),
                url=url,
                model=Note,
                ids="results.*.id",
            )
        )

    message = str(info.value)
    assert "GAP" in message
    assert "GET /notes/leaky/" in message
    assert "bob" in message
    assert "contenttypes.Note" in message
    assert str(demo.note_pk) in message
    assert str(demo.draft_pk) in message
    assert str(demo.bob_note_pk) not in message
    assert info.value.findings[0].leaked == [demo.note_pk, demo.draft_pk]


def test_correct_list_matches_the_policy(demo, checked):
    finding = checked.check(
        ListCase(
            principal=Principal(demo.bob, label="bob"),
            url="/notes/own/",
            model=Note,
            ids="results.*.id",
        )
    )

    assert finding.verdict == "OK"
    assert finding.view_ids == [demo.bob_note_pk]
    assert finding.visible_ids == [demo.bob_note_pk]


def test_correct_list_allows_the_owner(demo, checked):
    # If the configured context were not applied, the policy would hide
    # Alice's rows while the view still returns them, and check would raise.
    finding = checked.check(
        ListCase(
            principal=Principal(demo.alice, label="alice"),
            url="/notes/own/",
            model=Note,
            ids="results.*.id",
        )
    )

    assert finding.verdict == "OK"
    assert finding.view_ids == [demo.note_pk, demo.draft_pk]
    assert finding.visible_ids == [demo.note_pk, demo.draft_pk]


def test_list_omitting_a_visible_row_is_stricter(demo, checked):
    finding = checked.check(
        ListCase(
            principal=Principal(demo.alice, label="alice"),
            url="/notes/partial/",
            model=Note,
            ids="results.*.id",
        )
    )

    assert finding.verdict == "STRICTER"
    assert finding.is_failure is False
    assert finding.view_ids == [demo.note_pk]
    assert finding.visible_ids == [demo.note_pk, demo.draft_pk]
    assert finding.omitted == [demo.draft_pk]


def test_denied_list_for_anonymous_is_ok(demo, checked):
    finding = checked.check(
        ListCase(
            principal=Principal(None, label="anonymous"),
            url="/notes/leaky/",
            model=Note,
            ids="results.*.id",
        )
    )

    assert finding.verdict == "OK"
    assert finding.view_status == 403
    assert finding.view_ids == []
    assert finding.visible_ids == []


def test_leaky_update_is_a_gap(demo, checked):
    url = f"/notes/{demo.note_pk}/leaky-update/"
    with pytest.raises(ParityFailure) as info:
        checked.check(
            WriteCase(
                principal=Principal(demo.bob, label="bob"),
                url=url,
                model=Note,
                pk=demo.note_pk,
                values={"title": "updated"},
                method="PATCH",
            )
        )

    message = str(info.value)
    assert "GAP" in message
    assert "PATCH" in message
    assert url in message
    assert "bob" in message
    assert "update" in message


def test_leaky_update_to_a_foreign_owner_is_a_gap(demo, checked):
    url = f"/notes/{demo.bob_note_pk}/leaky-reassign/{demo.alice.pk}/"
    with pytest.raises(ParityFailure) as info:
        checked.check(
            WriteCase(
                principal=Principal(demo.bob, label="bob"),
                url=url,
                model=Note,
                pk=demo.bob_note_pk,
                values={"owner_id": demo.alice.pk},
                method="PATCH",
            )
        )

    assert "GAP" in str(info.value)
    assert "update" in str(info.value)


def test_correct_update_matches_the_policy(demo, checked):
    finding = checked.check(
        WriteCase(
            principal=Principal(demo.alice, label="alice"),
            url=f"/notes/{demo.note_pk}/correct-update/",
            model=Note,
            pk=demo.note_pk,
            values={"title": "updated"},
            method="PATCH",
        )
    )

    assert finding.verdict == "OK"
    assert finding.view_status == 204
    assert finding.policy_allowed is True


def test_strict_update_is_stricter_and_not_a_failure(demo, checked):
    finding = checked.check(
        WriteCase(
            principal=Principal(demo.alice, label="alice"),
            url=f"/notes/{demo.note_pk}/strict-update/",
            model=Note,
            pk=demo.note_pk,
            values={"title": "x"},
            method="PATCH",
            operation="update",
        )
    )

    assert finding.verdict == "STRICTER"
    assert finding.is_failure is False
    assert finding.view_status == 403
    assert finding.policy_allowed is True
    assert "policy allows" in finding.message
    assert "update" in finding.message


def test_leaky_delete_is_a_gap(demo, checked):
    url = f"/notes/{demo.note_pk}/leaky-delete/"
    with pytest.raises(ParityFailure) as info:
        checked.check(
            WriteCase(
                principal=Principal(demo.bob, label="bob"),
                url=url,
                model=Note,
                pk=demo.note_pk,
                method="DELETE",
            )
        )

    assert "GAP" in str(info.value)
    assert "DELETE" in str(info.value)
    assert "delete" in str(info.value)


def test_correct_delete_matches_the_policy(demo, checked):
    finding = checked.check(
        WriteCase(
            principal=Principal(demo.bob, label="bob"),
            url=f"/notes/{demo.note_pk}/correct-delete/",
            model=Note,
            pk=demo.note_pk,
            method="DELETE",
        )
    )

    assert finding.verdict == "OK"
    assert finding.view_status == 404
    assert finding.policy_allowed is False


def test_leaky_create_with_a_foreign_owner_is_a_gap(demo, checked):
    url = f"/notes/create/{demo.alice.pk}/leaky/"
    with pytest.raises(ParityFailure) as info:
        checked.check(
            WriteCase(
                principal=Principal(demo.bob, label="bob"),
                url=url,
                model=Note,
                values={"owner_id": demo.alice.pk, "title": "new"},
                method="POST",
            )
        )

    assert "GAP" in str(info.value)
    assert "insert" in str(info.value)


def test_correct_create_matches_the_policy(demo, checked):
    finding = checked.check(
        WriteCase(
            principal=Principal(demo.bob, label="bob"),
            url="/notes/create/correct/",
            model=Note,
            values={"owner_id": demo.bob.pk, "title": "new"},
            method="POST",
        )
    )

    assert finding.verdict == "OK"
    assert finding.view_status == 201
    assert finding.policy_allowed is True


def test_reported_grants_make_a_write_check_pass(demo, checked):
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL("REVOKE INSERT ON {} FROM {}, {}").format(
                sql.Identifier("rlsparity_demo_note"),
                sql.Identifier(ENFORCED_ROLE),
                sql.Identifier(BYPASS_ROLE),
            )
        )
        cursor.execute(
            sql.SQL("REVOKE USAGE ON SEQUENCE {} FROM {}, {}").format(
                sql.Identifier("rlsparity_demo_note_id_seq"),
                sql.Identifier(ENFORCED_ROLE),
                sql.Identifier(BYPASS_ROLE),
            )
        )

    checked_case = WriteCase(
        principal=Principal(demo.bob, label="bob"),
        url="/notes/create/correct/",
        model=Note,
        values={"owner_id": demo.bob.pk, "title": "new"},
        method="POST",
    )
    with pytest.raises(RoleMissingWriteGrant):
        checked.check(checked_case)

    grants = checked.missing_grants([checked_case])
    assert [grant.sql for grant in grants] == [
        f'GRANT INSERT ON "rlsparity_demo_note" TO "{ENFORCED_ROLE}"',
        f'GRANT INSERT ON "rlsparity_demo_note" TO "{BYPASS_ROLE}"',
        f'GRANT USAGE ON SEQUENCE "public"."rlsparity_demo_note_id_seq" TO "{ENFORCED_ROLE}"',
        f'GRANT USAGE ON SEQUENCE "public"."rlsparity_demo_note_id_seq" TO "{BYPASS_ROLE}"',
    ]
    with connection.cursor() as cursor:
        for grant in grants:
            cursor.execute(grant.sql)

    finding = checked.check(checked_case)
    assert finding.verdict == "OK"
    assert checked.missing_grants([checked_case]) == []


def test_report_records_a_detail_a_list_and_a_write_case(demo, checked):
    RECORDS.clear()
    bob = Principal(demo.bob, label="bob")
    cases = [
        Case(principal=bob, url=f"/notes/{demo.note_pk}/correct/", model=Note, pk=demo.note_pk),
        ListCase(principal=bob, url="/notes/own/", model=Note, ids="results.*.id"),
        WriteCase(
            principal=bob,
            url=f"/notes/{demo.note_pk}/leaky-update/",
            model=Note,
            pk=demo.note_pk,
            values={"title": "updated"},
            method="PATCH",
        ),
    ]
    with pytest.raises(ParityFailure):
        checked.check_all(cases)

    report = build_report(RECORDS)

    assert [(case["kind"], case["verdict"]) for case in report["cases"]] == [
        ("detail", "OK"),
        ("list", "OK"),
        ("write", "GAP"),
    ]
    assert report["summary"] == {"cases": 3, "gap": 1, "stricter": 0, "ok": 2, "errored": 0}
    assert report["mismatches"][0]["index"] == 2
