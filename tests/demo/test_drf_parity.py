"""DRF demo parity checks: paginated lists and token-authenticated detail."""

import pytest
from tests.demo.models import Note

from rlsparity import Case, ListCase, ParityFailure, Principal
from rlsparity.drf import drf_ids, drf_next_url
from rlsparity.probes import UnclassifiedStatusError


def test_leaky_paginated_drf_list_is_a_gap_naming_the_page_2_id(drf_demo, drf_checked):
    with pytest.raises(ParityFailure) as info:
        drf_checked.check(
            ListCase(
                principal=Principal(drf_demo.alice, label="alice"),
                url="/api/notes-leaky/",
                model=Note,
                ids=drf_ids(),
                next_url=drf_next_url,
            )
        )

    finding = info.value.findings[0]
    assert finding.verdict == "GAP"
    assert finding.leaked == [drf_demo.bob_note_pk]
    assert finding.view_ids == sorted(
        [drf_demo.note_pk, drf_demo.draft_pk, drf_demo.third_pk, drf_demo.bob_note_pk]
    )
    assert finding.view_status == 200


def test_paginated_drf_list_without_following_is_not_a_gap(drf_demo, drf_checked):
    finding = drf_checked.check(
        ListCase(
            principal=Principal(drf_demo.alice, label="alice"),
            url="/api/notes-leaky/",
            model=Note,
            ids=drf_ids(),
        )
    )

    assert finding.verdict == "STRICTER"
    assert finding.is_failure is False
    assert finding.omitted == [drf_demo.third_pk]
    assert finding.view_ids == [drf_demo.note_pk, drf_demo.draft_pk]


def test_correct_paginated_drf_list_is_ok(drf_demo, drf_checked):
    finding = drf_checked.check(
        ListCase(
            principal=Principal(drf_demo.alice, label="alice"),
            url="/api/notes-own/",
            model=Note,
            ids=drf_ids(),
            next_url=drf_next_url,
        )
    )

    assert finding.verdict == "OK"
    assert finding.view_ids == [drf_demo.note_pk, drf_demo.draft_pk, drf_demo.third_pk]
    assert finding.visible_ids == finding.view_ids


def test_token_auth_view_is_ok_for_the_owner(drf_demo, drf_checked):
    finding = drf_checked.check(
        Case(
            principal=Principal(drf_demo.alice, label="alice"),
            url=f"/api/token-notes/{drf_demo.note_pk}/",
            model=Note,
            pk=drf_demo.note_pk,
        )
    )

    assert finding.verdict == "OK"
    assert finding.row_visible is True


def test_leaky_token_auth_detail_is_a_gap(drf_demo, drf_checked):
    with pytest.raises(ParityFailure) as info:
        drf_checked.check(
            Case(
                principal=Principal(drf_demo.bob, label="bob"),
                url=f"/api/token-notes/{drf_demo.note_pk}/",
                model=Note,
                pk=drf_demo.note_pk,
            )
        )

    assert "GAP" in str(info.value)


def test_401_is_denied_for_the_api_checker_only(drf_demo, rlsparity_api, rlsparity):
    case = Case(
        principal=Principal(None, label="anonymous"),
        url=f"/api/token-notes/{drf_demo.note_pk}/",
        model=Note,
        pk=drf_demo.note_pk,
    )

    finding = rlsparity_api.check(case)

    assert finding.verdict == "OK"
    assert finding.view_status == 401

    with pytest.raises(UnclassifiedStatusError, match="401"):
        rlsparity.check(case)
