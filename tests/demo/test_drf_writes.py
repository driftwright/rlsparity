"""DRF demo write parity checks: create, update and delete on a viewset."""

import pytest
from tests.demo.models import Note

from rlsparity import ParityFailure, Principal, WriteCase


def test_own_create_is_ok(drf_demo, drf_checked):
    finding = drf_checked.check(
        WriteCase(
            principal=Principal(drf_demo.bob, label="bob"),
            url="/api/notes-own/",
            model=Note,
            values={"owner_id": drf_demo.bob.pk, "title": "new"},
            method="POST",
            data={"title": "new"},
        )
    )

    assert finding.verdict == "OK"
    assert finding.view_status == 201
    assert finding.policy_allowed is True


def test_leaky_create_for_a_foreign_owner_is_a_gap(drf_demo, drf_checked):
    with pytest.raises(ParityFailure) as info:
        drf_checked.check(
            WriteCase(
                principal=Principal(drf_demo.bob, label="bob"),
                url="/api/notes-leaky/",
                model=Note,
                values={"owner_id": drf_demo.alice.pk, "title": "new"},
                method="POST",
                data={"owner": drf_demo.alice.pk, "title": "new"},
            )
        )

    message = str(info.value)
    assert "GAP" in message
    assert "insert" in message


def test_own_update_is_ok(drf_demo, drf_checked):
    finding = drf_checked.check(
        WriteCase(
            principal=Principal(drf_demo.alice, label="alice"),
            url=f"/api/notes-own/{drf_demo.note_pk}/",
            model=Note,
            pk=drf_demo.note_pk,
            values={"title": "updated"},
            method="PATCH",
            data={"title": "updated"},
        )
    )

    assert finding.verdict == "OK"
    assert finding.view_status == 200
    assert finding.policy_allowed is True


def test_leaky_update_is_a_gap(drf_demo, drf_checked):
    with pytest.raises(ParityFailure) as info:
        drf_checked.check(
            WriteCase(
                principal=Principal(drf_demo.bob, label="bob"),
                url=f"/api/notes-leaky/{drf_demo.note_pk}/",
                model=Note,
                pk=drf_demo.note_pk,
                values={"title": "updated"},
                method="PATCH",
                data={"title": "updated"},
            )
        )

    message = str(info.value)
    assert "GAP" in message
    assert "update" in message


def test_own_delete_is_ok(drf_demo, drf_checked):
    finding = drf_checked.check(
        WriteCase(
            principal=Principal(drf_demo.bob, label="bob"),
            url=f"/api/notes-own/{drf_demo.bob_note_pk}/",
            model=Note,
            pk=drf_demo.bob_note_pk,
            method="DELETE",
        )
    )

    assert finding.verdict == "OK"
    assert finding.view_status == 204
    assert finding.policy_allowed is True


def test_leaky_delete_is_a_gap(drf_demo, drf_checked):
    with pytest.raises(ParityFailure) as info:
        drf_checked.check(
            WriteCase(
                principal=Principal(drf_demo.bob, label="bob"),
                url=f"/api/notes-leaky/{drf_demo.note_pk}/",
                model=Note,
                pk=drf_demo.note_pk,
                method="DELETE",
            )
        )

    message = str(info.value)
    assert "GAP" in message
    assert "delete" in message
