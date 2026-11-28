"""Helpers for the PostgreSQL roles used by RLS parity checks."""

from contextlib import contextmanager

from psycopg import sql

ENFORCED_ROLE = "rlsparity_enforced"
BYPASS_ROLE = "rlsparity_bypass"

_ROLE_ATTRIBUTES = {
    ENFORCED_ROLE: sql.SQL("NOLOGIN NOSUPERUSER NOBYPASSRLS"),
    BYPASS_ROLE: sql.SQL("NOLOGIN NOSUPERUSER BYPASSRLS"),
}


def ensure_roles(connection):
    """Create and converge the RLS parity roles, granting both to current_user.

    ``connection`` is a Django/psycopg connection with an open transaction. The
    current user must be a PostgreSQL superuser; otherwise a RuntimeError is
    raised before any role is created. Missing roles are created, then both
    roles are ALTERed to their required attributes and granted to the current
    user. Re-running is a no-op for an already-correct setup.

    Requires an open transaction: CREATE/ALTER/GRANT are transactional, so the
    roles disappear again when the enclosing test transaction rolls back.
    """
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_user, rolsuper FROM pg_roles WHERE rolname = current_user")
        current_user, is_superuser = cursor.fetchone()

    if not is_superuser:
        raise RuntimeError(
            "rlsparity.ensure_roles requires a superuser connection to create and grant "
            f"roles; current_user is {current_user!r}."
        )

    for role, attributes in _ROLE_ATTRIBUTES.items():
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [role])
            if cursor.fetchone() is None:
                cursor.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(sql.Identifier(role)))

            cursor.execute(sql.SQL("ALTER ROLE {} {}").format(sql.Identifier(role), attributes))
            cursor.execute(
                sql.SQL("GRANT {} TO {}").format(sql.Identifier(role), sql.Identifier(current_user))
            )


@contextmanager
def as_role(connection, role, context=None, user=None):
    """Temporarily become ``role`` for one transaction block.

    Contract:

    1. An open transaction is required (``@pytest.mark.django_db`` provides
       one). ``SET LOCAL ROLE`` is a silent no-op outside a transaction, so
       this helper re-reads ``current_user`` and raises a RuntimeError if the
       switch did not happen.
    2. If ``context`` is given, it is called as ``context(cursor, user)`` after
       the switch, inside ``role``. ``user`` is forwarded verbatim and is
       otherwise opaque. ``context`` should apply settings with ``SET LOCAL``
       or ``set_config(..., true)`` so they are transaction-local.
    3. The block yields the connection.
    4. On normal exit ``RESET ROLE`` runs: ``current_user`` is the session user
       again for the rest of the transaction. Settings applied by ``context``
       are not unset at exit; they last until the transaction ends.
    5. On exception no reset is attempted; the enclosing transaction's
       rollback restores both the role and any settings.
    6. Blocks do not nest. ``session_user`` never changes (a PostgreSQL
       ``SET ROLE`` limit).
    """
    with connection.cursor() as cursor:
        cursor.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role)))
        cursor.execute("SELECT current_user")
        current_user = cursor.fetchone()[0]

    if current_user != role:
        raise RuntimeError(
            f"rlsparity.as_role could not switch current_user to {role!r} (still "
            f"{current_user!r}); SET LOCAL ROLE needs an open transaction, such as the "
            "one provided by @pytest.mark.django_db."
        )

    if context is not None:
        with connection.cursor() as cursor:
            context(cursor, user)

    yield connection

    with connection.cursor() as cursor:
        cursor.execute("RESET ROLE")
