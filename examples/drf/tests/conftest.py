"""Fixtures for the DRF example: roles, grants, tenants and their notes."""

from types import SimpleNamespace

import pytest
from django.contrib.auth.models import User
from django.db import connection, connections
from psycopg import sql

from api.models import Note, Tenant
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
def drf_example(settings, db, committed_roles):
    settings.RLSPARITY = {"context": set_tenant_context}

    # The db fixture already opened the per-test transaction, so the grants and
    # rows below roll back with the test.
    ensure_roles(connection)
    with connection.cursor() as cursor:
        cursor.execute(
            sql.SQL(
                "GRANT USAGE ON SCHEMA public TO {enforced}, {bypass};"
                "GRANT SELECT ON api_note TO {enforced};"
                "GRANT SELECT ON api_note, api_tenant, api_tenant_members, auth_user "
                "TO {bypass};"
                "GRANT SELECT ON api_tenant, api_tenant_members TO {enforced};"
                "GRANT INSERT, UPDATE, DELETE ON api_note TO {enforced}, {bypass};"
                "GRANT USAGE ON SEQUENCE api_note_id_seq TO {enforced}, {bypass}"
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
    alice_second = Note.objects.create(tenant=acme, author=alice, title="Acme review")
    alice_third = Note.objects.create(tenant=acme, author=alice, title="Acme retro")
    bob_note = Note.objects.create(tenant=bravo, author=bob, title="Bravo plan")

    return SimpleNamespace(
        acme=acme,
        bravo=bravo,
        alice=alice,
        bob=bob,
        alice_note=alice_note,
        alice_second=alice_second,
        alice_third=alice_third,
        bob_note=bob_note,
    )


@pytest.fixture
def checked(drf_example, rlsparity_api):
    """Build the API checker after drf_example has installed settings.RLSPARITY."""
    return rlsparity_api
