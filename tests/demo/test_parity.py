"""End-to-end parity checks for a deliberately leaky and a correct note view."""

import pytest
from tests.demo.models import Note

from rlsparity import Case, ParityFailure, Principal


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
