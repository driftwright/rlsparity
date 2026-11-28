"""Table-driven tests for the pure comparison logic."""

import pytest

from rlsparity.compare import GAP, OK, STRICTER, Finding, compare, verdict


@pytest.mark.parametrize(
    ("view_allowed", "row_visible", "expected", "fails"),
    [
        (True, False, GAP, True),
        (False, True, STRICTER, False),
        (True, True, OK, False),
        (False, False, OK, False),
    ],
)
def test_verdict_table(view_allowed, row_visible, expected, fails):
    assert verdict(view_allowed, row_visible) == expected

    finding = compare(
        view_allowed,
        row_visible,
        url="/photos/12/",
        principal="bob",
    )
    assert finding.verdict == expected
    assert finding.is_failure is fails


def test_gap_message_is_usable():
    finding = compare(
        True,
        False,
        url="/photos/12/",
        method="GET",
        principal="bob",
        view_status=200,
        model="photo",
        pk=12,
    )

    message = finding.message
    assert message.splitlines()[0].startswith("GAP")
    for part in ("GAP", "GET", "/photos/12/", "bob", "200", "hides", "photo.12"):
        assert part in message


def test_stricter_message_is_usable():
    finding = compare(
        False,
        True,
        url="/photos/12/",
        method="GET",
        principal="bob",
        view_status=404,
        model="photo",
        pk=12,
    )

    message = finding.message
    assert message.splitlines()[0].startswith("STRICTER")
    for part in ("STRICTER", "GET", "/photos/12/", "bob", "404", "allows", "photo.12"):
        assert part in message


@pytest.mark.parametrize(
    ("view_allowed", "row_visible"),
    [(True, True), (False, False)],
)
def test_ok_cells_pass_without_a_failure_message(view_allowed, row_visible):
    finding = compare(
        view_allowed,
        row_visible,
        url="/notes/1/",
        principal="alice",
    )

    assert finding.verdict == OK
    assert not finding.is_failure
    assert finding.message == ""


def test_finding_keeps_optional_case_context_and_formats_without_a_status():
    finding = Finding(
        verdict=GAP,
        url="/photos/12/",
        view_allowed=True,
        row_visible=False,
    )

    assert finding.method is None
    assert finding.view_status is None
    assert finding.is_failure is True
    assert "GAP" in finding.message
    assert "/photos/12/" in finding.message
    assert "view allowed the request" in finding.message


def test_finding_rejects_a_verdict_that_contradicts_the_table():
    with pytest.raises(ValueError, match="GAP"):
        Finding(verdict=GAP, view_allowed=False, row_visible=False, url="/x/")
