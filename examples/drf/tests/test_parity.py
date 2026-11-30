"""DRF parity checks for the two-tenant example."""

import pytest

from api.models import Note
from rlsparity import Case, ListCase, ParityFailure, Principal, WriteCase
from rlsparity.drf import drf_ids, drf_next_url


def test_leaky_list_leaks_the_other_tenant_on_page_two(drf_example, checked):
    url = "/api/notes-leaky/"
    with pytest.raises(ParityFailure) as info:
        checked.check(
            ListCase(
                principal=Principal(drf_example.alice, label="alice"),
                url=url,
                model=Note,
                ids=drf_ids(),
                next_url=drf_next_url,
            )
        )

    finding = info.value.findings[0]
    assert finding.verdict == "GAP"
    assert finding.view_ids == [
        drf_example.alice_note.pk,
        drf_example.alice_second.pk,
        drf_example.alice_third.pk,
        drf_example.bob_note.pk,
    ]
    assert finding.leaked == [drf_example.bob_note.pk]


def test_leaky_list_without_next_url_is_stricter_on_page_one(drf_example, checked):
    finding = checked.check(
        ListCase(
            principal=Principal(drf_example.alice, label="alice"),
            url="/api/notes-leaky/",
            model=Note,
            ids=drf_ids(),
        )
    )

    assert finding.verdict == "STRICTER"
    assert finding.is_failure is False
    assert finding.leaked == []
    assert finding.omitted == [drf_example.alice_third.pk]


def test_correct_list_matches_the_policy(drf_example, checked):
    finding = checked.check(
        ListCase(
            principal=Principal(drf_example.alice, label="alice"),
            url="/api/notes-correct/",
            model=Note,
            ids=drf_ids(),
            next_url=drf_next_url,
        )
    )

    assert finding.verdict == "OK"
    assert finding.view_ids == [
        drf_example.alice_note.pk,
        drf_example.alice_second.pk,
        drf_example.alice_third.pk,
    ]


def test_leaky_detail_of_another_tenants_note_is_a_gap(drf_example, checked):
    url = f"/api/notes-leaky/{drf_example.bob_note.pk}/"
    with pytest.raises(ParityFailure) as info:
        checked.check(
            Case(
                principal=Principal(drf_example.alice, label="alice"),
                url=url,
                model=Note,
                pk=drf_example.bob_note.pk,
            )
        )

    assert "GAP" in str(info.value)
    assert url in str(info.value)


def test_correct_detail_denies_and_allows_the_right_rows(drf_example, checked):
    alice = Principal(drf_example.alice, label="alice")
    denied = checked.check(
        Case(
            principal=alice,
            url=f"/api/notes-correct/{drf_example.bob_note.pk}/",
            model=Note,
            pk=drf_example.bob_note.pk,
        )
    )
    allowed = checked.check(
        Case(
            principal=alice,
            url=f"/api/notes-correct/{drf_example.alice_note.pk}/",
            model=Note,
            pk=drf_example.alice_note.pk,
        )
    )

    assert denied.verdict == "OK"
    assert denied.row_visible is False
    assert allowed.verdict == "OK"
    assert allowed.row_visible is True


def test_leaky_update_of_another_tenants_note_is_a_gap(drf_example, checked):
    url = f"/api/notes-leaky/{drf_example.bob_note.pk}/"
    with pytest.raises(ParityFailure) as info:
        checked.check(
            WriteCase(
                principal=Principal(drf_example.alice, label="alice"),
                url=url,
                model=Note,
                pk=drf_example.bob_note.pk,
                values={"title": "updated"},
                method="PATCH",
                data={"title": "updated"},
            )
        )

    assert "GAP" in str(info.value)
    assert "update" in str(info.value)


def test_correct_update_of_own_note_is_ok(drf_example, checked):
    finding = checked.check(
        WriteCase(
            principal=Principal(drf_example.alice, label="alice"),
            url=f"/api/notes-correct/{drf_example.alice_note.pk}/",
            model=Note,
            pk=drf_example.alice_note.pk,
            values={"title": "updated"},
            method="PATCH",
            data={"title": "updated"},
        )
    )

    assert finding.verdict == "OK"
    assert finding.view_status == 200
    assert finding.policy_allowed is True


def test_leaky_create_for_another_tenant_is_a_gap(drf_example, checked):
    with pytest.raises(ParityFailure) as info:
        checked.check(
            WriteCase(
                principal=Principal(drf_example.bob, label="bob"),
                url="/api/notes-leaky/",
                model=Note,
                values={
                    "tenant_id": drf_example.acme.pk,
                    "author_id": drf_example.bob.pk,
                    "title": "new",
                },
                method="POST",
                data={
                    "tenant": drf_example.acme.pk,
                    "author": drf_example.bob.pk,
                    "title": "new",
                },
            )
        )

    assert "GAP" in str(info.value)
    assert "insert" in str(info.value)


def test_correct_create_uses_the_request_users_tenant(drf_example, checked):
    finding = checked.check(
        WriteCase(
            principal=Principal(drf_example.bob, label="bob"),
            url="/api/notes-correct/",
            model=Note,
            values={
                "tenant_id": drf_example.bravo.pk,
                "author_id": drf_example.bob.pk,
                "title": "new",
            },
            method="POST",
            data={"title": "new"},
        )
    )

    assert finding.verdict == "OK"
    assert finding.view_status == 201
    assert finding.policy_allowed is True
