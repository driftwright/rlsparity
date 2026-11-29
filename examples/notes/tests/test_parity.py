"""Parity checks for the multi-tenant notes example."""

import pytest

from notes.models import Note
from rlsparity import Case, ListCase, ParityFailure, Principal, case_matrix


def test_leaky_detail_is_a_gap(notes_setup, checked):
    url = f"/notes/{notes_setup.alice_note.pk}/leaky/"
    with pytest.raises(ParityFailure) as info:
        checked.check(
            Case(
                principal=Principal(notes_setup.bob, label="bob"),
                url=url,
                model=Note,
                pk=notes_setup.alice_note.pk,
            )
        )

    message = str(info.value)
    assert "GAP" in message
    assert url in message
    assert "bob" in message


def test_correct_detail_matches_the_policy(notes_setup, checked):
    finding = checked.check(
        Case(
            principal=Principal(notes_setup.bob, label="bob"),
            url=f"/notes/{notes_setup.alice_note.pk}/correct/",
            model=Note,
            pk=notes_setup.alice_note.pk,
        )
    )

    assert finding.verdict == "OK"


def test_leaky_detail_leaks_between_both_principals(notes_setup, checked):
    principals = [
        Principal(notes_setup.alice, label="alice"),
        Principal(notes_setup.bob, label="bob"),
    ]
    pks = [notes_setup.alice_note.pk, notes_setup.bob_note.pk]
    cases = case_matrix(principals, model=Note, pks=pks, url="/notes/{pk}/leaky/")

    with pytest.raises(ParityFailure) as info:
        checked.check_all(cases)

    assert len(info.value.findings) == 2
    assert {(finding.principal, finding.pk) for finding in info.value.findings} == {
        ("alice", notes_setup.bob_note.pk),
        ("bob", notes_setup.alice_note.pk),
    }


def test_correct_detail_matches_the_policy_for_both_principals(notes_setup, checked):
    principals = [
        Principal(notes_setup.alice, label="alice"),
        Principal(notes_setup.bob, label="bob"),
    ]
    pks = [notes_setup.alice_note.pk, notes_setup.bob_note.pk]
    cases = case_matrix(principals, model=Note, pks=pks, url="/notes/{pk}/correct/")

    findings = checked.check_all(cases)

    assert len(findings) == 4
    assert all(not finding.is_failure for finding in findings)
    assert sum(finding.view_allowed for finding in findings) == 2
    assert sum(finding.row_visible for finding in findings) == 2


def test_leaky_list_is_a_gap(notes_setup, checked):
    url = "/notes/leaky/"
    with pytest.raises(ParityFailure) as info:
        checked.check(
            ListCase(
                principal=Principal(notes_setup.bob, label="bob"),
                url=url,
                model=Note,
                ids="results.*.id",
            )
        )

    message = str(info.value)
    assert "GAP" in message
    assert url in message
    assert notes_setup.alice_note.pk in info.value.findings[0].leaked


def test_correct_list_matches_the_policy(notes_setup, checked):
    finding = checked.check(
        ListCase(
            principal=Principal(notes_setup.bob, label="bob"),
            url="/notes/correct/",
            model=Note,
            ids="results.*.id",
        )
    )

    assert finding.verdict == "OK"
    assert notes_setup.alice_note.pk not in finding.view_ids
