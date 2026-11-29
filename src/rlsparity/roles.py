"""Helpers for the PostgreSQL roles used by RLS parity checks."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from psycopg import sql

ENFORCED_ROLE = "rlsparity_enforced"
BYPASS_ROLE = "rlsparity_bypass"

_ROLE_ATTRIBUTES = {
    ENFORCED_ROLE: sql.SQL("NOLOGIN NOSUPERUSER NOBYPASSRLS"),
    BYPASS_ROLE: sql.SQL("NOLOGIN NOSUPERUSER BYPASSRLS"),
}

# (rolsuper, rolbypassrls, rolcanlogin) as read from pg_roles.
_REQUIRED_ATTRIBUTES = {
    ENFORCED_ROLE: (False, False, False),
    BYPASS_ROLE: (False, True, False),
}


def _role_state(connection: Any) -> tuple[dict[str, tuple[Any, ...]], set[str]]:
    """Read the required roles and the current user's direct memberships."""
    roles = list(_ROLE_ATTRIBUTES)
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT rolname, rolsuper, rolbypassrls, rolcanlogin "
            "FROM pg_roles WHERE rolname = ANY(%s)",
            [roles],
        )
        existing = {row[0]: tuple(row[1:]) for row in cursor.fetchall()}

        # pg_has_role() is always true for a superuser, so read the membership
        # catalog directly to tell whether a GRANT is still missing.
        cursor.execute(
            "SELECT r.rolname FROM pg_auth_members m "
            "JOIN pg_roles r ON r.oid = m.roleid "
            "JOIN pg_roles u ON u.oid = m.member "
            "WHERE u.rolname = current_user AND r.rolname = ANY(%s)",
            [roles],
        )
        memberships = {row[0] for row in cursor.fetchall()}

    return existing, memberships


def _create_role(connection: Any, role: str) -> None:
    """Create ``role``, tolerating a concurrent CREATE ROLE for the same name."""
    create = sql.SQL("CREATE ROLE {} NOLOGIN").format(sql.Identifier(role))
    body = sql.SQL("BEGIN {}; EXCEPTION WHEN duplicate_object THEN NULL; END").format(create)
    with connection.cursor() as cursor:
        cursor.execute(sql.SQL("DO {}").format(sql.Literal(body.as_string(None))))


def ensure_roles(connection: Any) -> None:
    """Create and converge the RLS parity roles, granting both to current_user.

    ``connection`` is a Django/psycopg connection, with or without an open
    transaction. The current user must be a PostgreSQL superuser; otherwise a
    RuntimeError is raised before any role is created. Missing roles are
    created, then only the roles whose attributes are wrong are ALTERed and only
    missing memberships are granted. Re-running a correct setup is read-only.

    Roles are cluster-wide. A correct, committed setup therefore lets parallel
    test workers run this helper without taking role locks. A CREATE ROLE that
    loses a race to another session reports duplicate_object, which is caught
    and followed by the attribute and membership convergence.
    """
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_user, rolsuper FROM pg_roles WHERE rolname = current_user")
        current_user, is_superuser = cursor.fetchone()

    if not is_superuser:
        raise RuntimeError(
            "rlsparity.ensure_roles requires a superuser connection to create and grant "
            f"roles; current_user is {current_user!r}."
        )

    existing, memberships = _role_state(connection)

    for role, attributes in _ROLE_ATTRIBUTES.items():
        if role not in existing:
            _create_role(connection, role)

        if existing.get(role) != _REQUIRED_ATTRIBUTES[role]:
            with connection.cursor() as cursor:
                cursor.execute(sql.SQL("ALTER ROLE {} {}").format(sql.Identifier(role), attributes))

        if role not in memberships:
            with connection.cursor() as cursor:
                cursor.execute(
                    sql.SQL("GRANT {} TO {}").format(
                        sql.Identifier(role), sql.Identifier(current_user)
                    )
                )


@contextmanager
def as_role(
    connection: Any,
    role: str,
    context: Callable[[Any, Any], Any] | None = None,
    user: Any = None,
) -> Iterator[Any]:
    """Temporarily become ``role`` for one transaction block.

    Contract:

    1. An open transaction is required (``@pytest.mark.django_db`` provides
       one). ``SET LOCAL ROLE`` is a silent no-op outside a transaction. A
       Django connection is checked before switching: it must be in an atomic
       block or have autocommit disabled, otherwise a RuntimeError is raised
       before any SQL runs. Other connections are switched first and then
       checked by re-reading ``current_user``.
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
    in_atomic_block = getattr(connection, "in_atomic_block", None)
    get_autocommit = getattr(connection, "get_autocommit", None)
    is_django = in_atomic_block is not None or get_autocommit is not None

    if is_django and not in_atomic_block and (get_autocommit is None or get_autocommit()):
        raise RuntimeError(
            f"rlsparity.as_role could not switch current_user to {role!r}; "
            "SET LOCAL ROLE needs an open transaction, such as the one provided by "
            "@pytest.mark.django_db."
        )

    with connection.cursor() as cursor:
        cursor.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(role)))

    if not is_django:
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_user")
            current_user = cursor.fetchone()[0]

        if current_user != role:
            raise RuntimeError(
                f"rlsparity.as_role could not switch current_user to {role!r} (still "
                f"{current_user!r}); SET LOCAL ROLE needs an open transaction, such as "
                "the one provided by @pytest.mark.django_db."
            )

    if context is not None:
        with connection.cursor() as cursor:
            context(cursor, user)

    yield connection

    with connection.cursor() as cursor:
        cursor.execute("RESET ROLE")
