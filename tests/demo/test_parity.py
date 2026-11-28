"""End-to-end parity checks for a deliberately leaky and a correct note view."""

import pytest
from tests.demo.models import Note

from rlsparity import Case, ListCase, ParityFailure, Principal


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
