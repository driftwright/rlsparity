"""Fixtures for the notes example: roles, grants, tenants and their notes."""

from types import SimpleNamespace

import pytest
from django.contrib.auth.models import User
from django.db import connection, connections
from psycopg import sql

from notes.models import Note, Tenant
from rlsparity import BYPASS_ROLE, ENFORCED_ROLE, ensure_roles


def set_tenant_context(cursor, user):
    """Expose the user's tenant to the policy through a transaction-local setting."""
    tenant = "" if user is None else str(user.tenants.get().pk)
    cursor.execute("SELECT set_config('app.tenant_id', %s, true)", [tenant])


@pytest.fixture(scope="session")
def committed_roles(django_db_setup, django_db_blocker):
    """Create the parity roles once, outside the per-test transaction."""
    with django_db_blocker.unblock():
        ensure_roles(connections["default"])


@pytest.fixture
def notes_setup(settings, db, committed_roles):
    settings.RLSPARITY = {
        "context": set_tenant_context,
        "allowed_statuses": {200},
        "denied_statuses": {403, 404},
    }

    # The db fixture already opened the per-test transaction, so the grants and
    # rows below roll back with the test.
    ensure_roles(connection)
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL(
                "GRANT USAGE ON SCHEMA public TO {enforced}, {bypass};"
                "GRANT SELECT ON notes_note TO {enforced};"
                "GRANT SELECT ON notes_note, auth_user TO {bypass};"
                "GRANT SELECT ON notes_tenant, notes_tenant_members TO {enforced}, {bypass}"
            ).format(
                enforced=sql.Identifier(ENFORCED_ROLE),
                bypass=sql.Identifier(BYPASS_ROLE),
            )
        )

    acme = Tenant.objects.create(name="acme")
    bravo = Tenant.objects.create(name="bravo")
    alice = User.objects.create_user("alice")
    bob = User.objects.create_user("bob")
    acme.members.add(alice)
    bravo.members.add(bob)
    alice_note = Note.objects.create(tenant=acme, author=alice, title="Acme plan")
    bob_note = Note.objects.create(tenant=bravo, author=bob, title="Bravo plan")

    return SimpleNamespace(
        acme=acme,
        bravo=bravo,
        alice=alice,
        bob=bob,
        alice_note=alice_note,
        bob_note=bob_note,
    )


@pytest.fixture
def checked(notes_setup, rlsparity):
    """Build rlsparity after notes_setup has installed settings.RLSPARITY."""
    return rlsparity
