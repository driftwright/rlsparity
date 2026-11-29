from types import SimpleNamespace

import pytest
from django.db import connection

from rlsparity import PreconditionError, check_preconditions, ensure_roles
from rlsparity.identifiers import _RESERVED, table_hint

ORDINARY_NAMES = ["notes_note", "rlsparity_note", "public", "users", "a1"]


@pytest.fixture
def roles(db):
    ensure_roles(connection)


def test_keyword_table_name_is_quoted_in_a_real_precondition_error(roles):
    table = "fetch"
    model = SimpleNamespace(_meta=SimpleNamespace(db_table=table, pk=SimpleNamespace(column="id")))
    with connection.cursor() as cursor:
        cursor.execute(f'CREATE TABLE "{table}" (id integer PRIMARY KEY, owner_id integer)')
        cursor.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
        cursor.execute(f'GRANT SELECT ON "{table}" TO rlsparity_bypass')

    with pytest.raises(PreconditionError, match='GRANT SELECT ON "fetch"') as info:
        check_preconditions(connection, model, 1)

    assert "GRANT SELECT ON fetch" not in str(info.value)


def test_every_reserved_keyword_is_quoted_like_quote_ident(db):
    with connection.cursor() as cursor:
        for word in _RESERVED:
            cursor.execute("SELECT quote_ident(%s)", [word])
            assert table_hint(word) == cursor.fetchone()[0] == f'"{word}"'

        sample = sorted(_RESERVED)[:12] + ORDINARY_NAMES
        for word in sample:
            cursor.execute("SELECT quote_ident(%s)", [word])
            assert table_hint(word) == cursor.fetchone()[0]
