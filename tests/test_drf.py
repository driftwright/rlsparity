"""Unit tests for the DRF response adapter and the API fixture."""

import pytest
from django.db import connection

from rlsparity.drf import drf_ids, drf_next_url
from rlsparity.plugin import ParityChecker

EXPECTED_SHAPE_ERROR = (
    "unsupported response shape for drf_ids: expected a top-level JSON list or an "
    "object with a 'results' list"
)


class FakeResponse:
    """Stand-in for a response whose only useful method is ``json()``."""

    def __init__(self, payload):
        self.payload = payload

    def json(self):
        return self.payload


def test_drf_ids_reads_a_bare_list():
    assert drf_ids()(FakeResponse([{"id": 3}, {"id": 7}])) == [3, 7]


def test_drf_ids_reads_a_paginated_object():
    response = FakeResponse({"count": 2, "results": [{"id": 3}, {"id": 7}]})

    assert drf_ids()(response) == [3, 7]


def test_drf_ids_reads_another_field():
    assert drf_ids(field="pk")(FakeResponse([{"pk": 9}])) == [9]


def test_drf_ids_rejects_an_unknown_shape():
    with pytest.raises(ValueError) as info:
        drf_ids()(FakeResponse({"detail": "nope"}))

    assert str(info.value) == EXPECTED_SHAPE_ERROR


def test_drf_ids_rejects_an_item_missing_the_field():
    with pytest.raises(ValueError, match="item missing field 'id'"):
        drf_ids()(FakeResponse([{"title": "x"}]))


def test_drf_next_url_keeps_only_path_and_query():
    response = FakeResponse({"next": "http://other.example.com/api/notes/?page=2"})

    assert drf_next_url(response) == "/api/notes/?page=2"


def test_drf_next_url_is_none_at_the_last_page():
    assert drf_next_url(FakeResponse({"next": None})) is None


def test_drf_next_url_is_none_without_the_key():
    assert drf_next_url(FakeResponse({"results": []})) is None


def test_api_parity_checker_uses_the_drf_status_defaults(db):
    pytest.importorskip("rest_framework")
    from rest_framework.test import APIClient

    from rlsparity.drf import api_parity_checker

    checker = api_parity_checker(connection, {})

    assert checker.config["allowed_statuses"] == {200, 201, 202, 204}
    assert checker.config["denied_statuses"] == {401, 403, 404}
    assert isinstance(checker.client, APIClient)


def test_api_parity_checker_keeps_explicit_statuses(db):
    pytest.importorskip("rest_framework")
    from rlsparity.drf import api_parity_checker

    checker = api_parity_checker(connection, {"denied_statuses": {403}})

    assert checker.config["denied_statuses"] == {403}
    assert checker.config["allowed_statuses"] == {200, 201, 202, 204}


def test_rlsparity_api_fixture_uses_an_api_client(db, request):
    pytest.importorskip("rest_framework")
    from rest_framework.test import APIClient

    rlsparity_api = request.getfixturevalue("rlsparity_api")

    assert isinstance(rlsparity_api, ParityChecker)
    assert isinstance(rlsparity_api.client, APIClient)
