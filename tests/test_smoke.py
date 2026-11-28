import dataclasses

import pytest
from django.db import connection

from rlsparity import Case, ListCase, Principal, WriteCase
from rlsparity.plugin import ParityChecker


def test_principal_dataclass():
    anon = Principal(None, label="anonymous")
    assert anon.user is None
    assert anon.label == "anonymous"
    assert Principal().user is None
    assert [field.name for field in dataclasses.fields(Principal)] == ["user", "label"]


def test_case_dataclass():
    principal = Principal(None, label="anonymous")
    case = Case(principal=principal, url="/photos/12/", model=None, pk=12)
    assert case.principal is principal
    assert case.url == "/photos/12/"
    assert case.model is None
    assert case.pk == 12
    assert [field.name for field in dataclasses.fields(Case)] == [
        "principal", "url", "model", "pk", "method", "data",
    ]  # fmt: skip


def test_list_case_dataclass():
    principal = Principal(None, label="anonymous")
    case = ListCase(principal=principal, url="/notes/", model=None, ids="results.*.id")
    assert case.principal is principal
    assert case.url == "/notes/"
    assert case.model is None
    assert case.ids == "results.*.id"
    assert case.method == "GET"
    assert case.data is None
    assert case.next_url is None
    assert [field.name for field in dataclasses.fields(ListCase)] == [
        "principal", "url", "model", "ids", "method", "data", "next_url",
    ]  # fmt: skip


def test_write_case_dataclass():
    principal = Principal(None, label="anonymous")
    case = WriteCase(principal=principal, url="/notes/", model=None)
    assert case.principal is principal
    assert case.url == "/notes/"
    assert case.model is None
    assert case.pk is None
    assert case.values is None
    assert case.method == "POST"
    assert case.data is None
    assert case.operation is None
    assert [field.name for field in dataclasses.fields(WriteCase)] == [
        "principal", "url", "model", "pk", "values", "method", "data", "operation",
    ]  # fmt: skip


def test_rlsparity_fixture(rlsparity):
    assert isinstance(rlsparity, ParityChecker)


@pytest.mark.django_db
def test_postgres_connection():
    assert connection.vendor == "postgresql"
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database(), current_user")
        row = cursor.fetchone()
    assert row is not None
    assert row[0].endswith("rlsparity_test")
    assert row[1]
