"""Table-driven tests for the pure comparison logic."""

import pytest

from rlsparity.compare import (
    GAP,
    OK,
    STRICTER,
    Finding,
    ListFinding,
    WriteFinding,
    compare,
    compare_ids,
    compare_write,
    verdict,
)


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


@pytest.mark.parametrize(
    ("view_ids", "visible_ids", "expected", "fails", "leaked", "omitted"),
    [
        ([1, 2], [1, 2], OK, False, [], []),
        ([1, 2], [1], GAP, True, [2], []),
        ([1], [1, 2], STRICTER, False, [], [2]),
        ([], [], OK, False, [], []),
        ([1], [], GAP, True, [1], []),
        ([], [1], STRICTER, False, [], [1]),
    ],
)
def test_compare_ids_verdict_table(view_ids, visible_ids, expected, fails, leaked, omitted):
    finding = compare_ids(view_ids, visible_ids, url="/notes/")

    assert finding.verdict == expected
    assert finding.is_failure is fails
    assert finding.leaked == leaked
    assert finding.omitted == omitted


def test_gap_message_names_ids_and_lists_omitted():
    finding = compare_ids(
        [1, 3], [1, 2], url="/notes/leaky/", method="GET", principal="bob",
        view_status=200, model="note",
    )  # fmt: skip

    message = finding.message
    assert message.splitlines()[0] == "GAP  GET /notes/leaky/  as bob"
    for part in ("GAP", "200", "model note", "leaked ids [3]", "omitted ids [2]"):
        assert part in message
    assert "later page" not in message
    assert "next_url" not in message


def test_stricter_message_names_omitted_ids():
    finding = compare_ids(
        [1], [1, 2], url="/notes/", method="GET", principal="bob",
        view_status=200, model="note",
    )  # fmt: skip

    message = finding.message
    assert message.splitlines()[0] == "STRICTER  GET /notes/  as bob"
    for part in ("STRICTER", "200", "omitted ids [2]"):
        assert part in message
    hint = "; those ids may be on a later page; pass next_url to check them"
    assert hint in message


def test_stricter_message_omits_the_hint_when_next_url_was_passed():
    finding = compare_ids(
        [1], [1, 2], url="/notes/", follows_next=True, method="GET", principal="bob",
        view_status=200, model="note",
    )  # fmt: skip

    message = finding.message
    assert "omitted ids [2]" in message
    assert "later page" not in message
    assert "next_url" not in message


def test_ok_message_is_empty():
    finding = compare_ids([2], [2], url="/notes/")

    assert finding.verdict == OK
    assert finding.message == ""


def test_list_finding_rejects_a_contradictory_verdict():
    with pytest.raises(ValueError, match="GAP"):
        ListFinding(verdict=OK, url="/notes/", view_ids=[1], visible_ids=[])


def test_list_finding_sorts_its_id_lists():
    finding = ListFinding(
        verdict=STRICTER, url="/notes/", view_ids=[3], visible_ids=[3, 1, 2]
    )  # fmt: skip

    assert finding.view_ids == [3] and finding.visible_ids == [1, 2, 3]
    assert finding.omitted == [1, 2]


@pytest.mark.parametrize(
    ("view_allowed", "policy_allowed", "expected", "fails"),
    [
        (True, False, GAP, True),
        (False, True, STRICTER, False),
        (True, True, OK, False),
        (False, False, OK, False),
    ],
)
def test_compare_write_verdict_table(view_allowed, policy_allowed, expected, fails):
    finding = compare_write(view_allowed, policy_allowed, url="/photos/12/", operation="update")

    assert finding.verdict == expected
    assert finding.is_failure is fails


def test_write_gap_message():
    finding = compare_write(
        True,
        False,
        url="/photos/12/",
        operation="update",
        method="PUT",
        principal="bob",
        view_status=204,
        model="photo",
        pk=12,
    )

    message = finding.message
    assert message.splitlines()[0] == "GAP  PUT /photos/12/  as bob"
    for part in ("GAP", "PUT", "/photos/12/", "bob", "204", "rejects", "update of photo.12"):
        assert part in message


def test_write_gap_message_without_a_pk():
    finding = compare_write(
        True,
        False,
        url="/photos/",
        operation="insert",
        method="POST",
        principal="bob",
        view_status=201,
        model="photo",
    )

    message = finding.message
    assert "policy rejects the insert for bob under RLS" in message
    assert "insert of" not in message
    assert "row" not in message


def test_write_stricter_message():
    finding = compare_write(
        False,
        True,
        url="/photos/12/",
        operation="delete",
        method="DELETE",
        principal="bob",
        view_status=403,
        model="photo",
        pk=12,
    )

    message = finding.message
    assert message.splitlines()[0] == "STRICTER  DELETE /photos/12/  as bob"
    for part in ("STRICTER", "403", "allows", "delete of photo.12"):
        assert part in message


@pytest.mark.parametrize(
    ("view_allowed", "policy_allowed"),
    [(True, True), (False, False)],
)
def test_ok_write_message_is_empty(view_allowed, policy_allowed):
    finding = compare_write(view_allowed, policy_allowed, url="/notes/1/", operation="update")

    assert finding.verdict == OK
    assert finding.message == ""


def test_write_finding_rejects_a_contradictory_verdict():
    with pytest.raises(ValueError, match="GAP"):
        WriteFinding(
            verdict=OK,
            url="/notes/1/",
            operation="update",
            view_allowed=True,
            policy_allowed=False,
        )
