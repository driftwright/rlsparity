"""Tests for case_matrix, with no database."""

import pytest

from rlsparity import Case, Principal, case_matrix


class Model:
    """A stand-in for a Django model."""


def test_builds_every_principal_and_row_in_principal_major_order():
    principals = [Principal(None, label="alice"), Principal(None, label="bob")]

    cases = case_matrix(principals, model=Model, pks=[1, 2, 3], url="/notes/{pk}/")

    assert len(cases) == 6
    assert all(isinstance(case, Case) for case in cases)
    assert [(case.principal.label, case.pk) for case in cases] == [
        ("alice", 1),
        ("alice", 2),
        ("alice", 3),
        ("bob", 1),
        ("bob", 2),
        ("bob", 3),
    ]
    assert [case.url for case in cases] == [f"/notes/{pk}/" for pk in [1, 2, 3, 1, 2, 3]]
    assert all(case.model is Model for case in cases)


def test_accepts_a_callable_url():
    cases = case_matrix(
        [Principal(None, label="alice")],
        model=Model,
        pks=[7],
        url=lambda pk: f"/notes/{pk}/detail/",
    )

    assert [case.url for case in cases] == ["/notes/7/detail/"]


def test_accepts_generators_and_keeps_duplicate_pks():
    principals = (Principal(None, label=f"p{index}") for index in range(2))
    pks = (pk for pk in [4, 4, 5])

    cases = case_matrix(principals, model=Model, pks=pks, url="/notes/{pk}/")

    assert len(cases) == 6
    assert [(case.principal.label, case.pk) for case in cases] == [
        ("p0", 4),
        ("p0", 4),
        ("p0", 5),
        ("p1", 4),
        ("p1", 4),
        ("p1", 5),
    ]


def test_forwards_method_and_data():
    data = {"title": "new"}

    cases = case_matrix(
        [Principal(None, label="alice")],
        model=Model,
        pks=[1],
        url="/notes/{pk}/",
        method="PATCH",
        data=data,
    )

    assert cases[0].method == "PATCH"
    assert cases[0].data is data


def test_empty_principals_or_pks_return_no_cases():
    principals = [Principal(None, label="alice")]

    assert case_matrix([], model=Model, pks=[1], url="/notes/{pk}/") == []
    assert case_matrix(principals, model=Model, pks=[], url="/notes/{pk}/") == []


def test_format_string_without_pk_raises_value_error():
    with pytest.raises(ValueError, match=r"\{pk\}"):
        case_matrix([Principal(None)], model=Model, pks=[1], url="/notes/")


def test_url_of_the_wrong_type_raises_type_error():
    with pytest.raises(TypeError):
        case_matrix([Principal(None)], model=Model, pks=[1], url=42)
