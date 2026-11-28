import dataclasses

import pytest
from django.db import connection

from rlsparity import Case, Principal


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
    assert [field.name for field in dataclasses.fields(Case)] == ["principal", "url", "model", "pk"]


def test_rlsparity_fixture(rlsparity):
    assert rlsparity is not None
    case = Case(principal=Principal(), url="/photos/12/", model=None, pk=12)
    with pytest.raises(NotImplementedError):
        rlsparity.check(case)


@pytest.mark.django_db
def test_postgres_connection():
    assert connection.vendor == "postgresql"
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database(), current_user")
        row = cursor.fetchone()
    assert row is not None
    assert row[0].endswith("rlsparity_test")
    assert row[1]
