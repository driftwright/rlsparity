"""Parse Django table names into PostgreSQL identifier parts."""

import re

from psycopg import sql

_SEPARATOR = re.compile(r'(?:"\s*\.\s*"|\s*\.\s*)')
_HINT_SAFE = re.compile(r"^[a-z_][a-z0-9_$]*$")
_RESERVED = frozenset(
    "all and any as asc between both by case cast check column constraint create cross "  # noqa: SIM905
    "current_date current_role current_time current_timestamp current_user default desc "
    "distinct do else end except false for foreign from full grant group having ilike in "
    "inner insert intersect into is join left like limit not null offset on or order outer "
    "primary references returning right select session_user table then to true union unique "
    "update user using values when where window with".split()
)


def table_parts(db_table):
    """Split a Django ``db_table`` into schema and table identifier parts.

    Handles a bare name, ``schema.table``, Django's ``schema"."table`` idiom and
    the fully quoted ``"schema"."table"`` form. Quoting is removed per part and
    case is preserved. A dot inside a quoted name still means a schema
    separator, which matches the rest of the package's existing behaviour.
    """
    parts = []
    for part in _SEPARATOR.split(db_table.strip()):
        part = part.strip().removeprefix('"').removesuffix('"')
        parts.append(part.replace('""', '"'))
    return parts


def quoted_table(db_table):
    """Return the table name quoted for catalog functions and SQL hints."""
    return sql.Identifier(*table_parts(db_table)).as_string(None)


def single_pk_column(meta):
    """Return the model's single primary-key column.

    A composite primary key leaves ``meta.pk.column`` as ``None``; rlsparity
    compares rows by one column, so fail with a precondition error instead of
    building an invalid SQL identifier.
    """
    column = meta.pk.column
    if column is not None:
        return column

    from rlsparity.preconditions import PreconditionError

    raise PreconditionError(
        f"model table {meta.db_table!r} uses a composite primary key; "
        "composite primary keys are not supported, so use a single-column primary key."
    )


def table_hint(db_table):
    """Return a table name for fix hints, quoting only when it needs quoting."""
    parts = table_parts(db_table)
    if all(_HINT_SAFE.match(part) and part not in _RESERVED for part in parts):
        return ".".join(parts)
    return quoted_table(db_table)
