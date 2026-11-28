import dataclasses

import pytest

from rlsparity import ENFORCED_ROLE, Grant, MissingGrants, PreconditionError


def test_grant_sql_for_table_schema_and_sequence():
    grant = Grant(role=ENFORCED_ROLE, privilege="INSERT", kind="table", name="notes_note")
    assert grant.sql == 'GRANT INSERT ON "notes_note" TO "rlsparity_enforced"'

    assert (
        Grant(role="rlsparity_bypass", privilege="USAGE", kind="schema", name="public").sql
        == 'GRANT USAGE ON SCHEMA "public" TO "rlsparity_bypass"'
    )
    assert (
        Grant(
            role=ENFORCED_ROLE,
            privilege="USAGE",
            kind="sequence",
            name="public.notes_note_id_seq",
        ).sql
        == 'GRANT USAGE ON SEQUENCE "public"."notes_note_id_seq" TO "rlsparity_enforced"'
    )

    assert dataclasses.is_dataclass(grant)
    with pytest.raises(dataclasses.FrozenInstanceError):
        grant.role = "someone-else"


def test_grant_sql_quotes_a_qualified_name():
    grant = Grant(
        role=ENFORCED_ROLE,
        privilege="SELECT",
        kind="table",
        name="rlsparity_grants.Loud",
    )

    assert grant.sql == 'GRANT SELECT ON "rlsparity_grants"."Loud" TO "rlsparity_enforced"'


def test_missing_grants_message_is_one_statement_per_line():
    grants = [
        Grant(role=ENFORCED_ROLE, privilege="SELECT", kind="table", name="notes_note"),
        Grant(role="rlsparity_bypass", privilege="USAGE", kind="schema", name="public"),
    ]

    error = MissingGrants(grants)

    assert str(error) == (
        'GRANT SELECT ON "notes_note" TO "rlsparity_enforced"\n'
        'GRANT USAGE ON SCHEMA "public" TO "rlsparity_bypass"'
    )
    assert error.grants == grants


def test_missing_grants_is_a_precondition_error():
    assert issubclass(MissingGrants, PreconditionError)
