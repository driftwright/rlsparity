"""Parse Django table names into PostgreSQL identifier parts."""

import re
from typing import Any

from psycopg import sql

_SEPARATOR = re.compile(r'(?:"\s*\.\s*"|\s*\.\s*)')
_HINT_SAFE = re.compile(r"^[a-z_][a-z0-9_$]*$")
# PostgreSQL 17 pg_get_keywords() words with catcode R, T or C: reserved,
# reserved (can be function or type) and non-reserved (cannot be function or
# type name). quote_ident() quotes exactly these keywords. Generated with:
#   SELECT word FROM pg_get_keywords() WHERE catcode IN ('R', 'T', 'C') ORDER BY word;
_RESERVED = frozenset(
    {
        "all",
        "analyse",
        "analyze",
        "and",
        "any",
        "array",
        "as",
        "asc",
        "asymmetric",
        "authorization",
        "between",
        "bigint",
        "binary",
        "bit",
        "boolean",
        "both",
        "case",
        "cast",
        "char",
        "character",
        "check",
        "coalesce",
        "collate",
        "collation",
        "column",
        "concurrently",
        "constraint",
        "create",
        "cross",
        "current_catalog",
        "current_date",
        "current_role",
        "current_schema",
        "current_time",
        "current_timestamp",
        "current_user",
        "dec",
        "decimal",
        "default",
        "deferrable",
        "desc",
        "distinct",
        "do",
        "else",
        "end",
        "except",
        "exists",
        "extract",
        "false",
        "fetch",
        "float",
        "for",
        "foreign",
        "freeze",
        "from",
        "full",
        "grant",
        "greatest",
        "group",
        "grouping",
        "having",
        "ilike",
        "in",
        "initially",
        "inner",
        "inout",
        "int",
        "integer",
        "intersect",
        "interval",
        "into",
        "is",
        "isnull",
        "join",
        "json",
        "json_array",
        "json_arrayagg",
        "json_exists",
        "json_object",
        "json_objectagg",
        "json_query",
        "json_scalar",
        "json_serialize",
        "json_table",
        "json_value",
        "lateral",
        "leading",
        "least",
        "left",
        "like",
        "limit",
        "localtime",
        "localtimestamp",
        "merge_action",
        "national",
        "natural",
        "nchar",
        "none",
        "normalize",
        "not",
        "notnull",
        "null",
        "nullif",
        "numeric",
        "offset",
        "on",
        "only",
        "or",
        "order",
        "out",
        "outer",
        "overlaps",
        "overlay",
        "placing",
        "position",
        "precision",
        "primary",
        "real",
        "references",
        "returning",
        "right",
        "row",
        "select",
        "session_user",
        "setof",
        "similar",
        "smallint",
        "some",
        "substring",
        "symmetric",
        "system_user",
        "table",
        "tablesample",
        "then",
        "time",
        "timestamp",
        "to",
        "trailing",
        "treat",
        "trim",
        "true",
        "union",
        "unique",
        "user",
        "using",
        "values",
        "varchar",
        "variadic",
        "verbose",
        "when",
        "where",
        "window",
        "with",
        "xmlattributes",
        "xmlconcat",
        "xmlelement",
        "xmlexists",
        "xmlforest",
        "xmlnamespaces",
        "xmlparse",
        "xmlpi",
        "xmlroot",
        "xmlserialize",
        "xmltable",
    }
)


def table_parts(db_table: str) -> list[str]:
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


def quoted_table(db_table: str) -> str:
    """Return the table name quoted for catalog functions and SQL hints."""
    return sql.Identifier(*table_parts(db_table)).as_string(None)


def single_pk_column(meta: Any) -> str:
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


def table_hint(db_table: str) -> str:
    """Return a table name for fix hints, quoting only when it needs quoting."""
    parts = table_parts(db_table)
    if all(_HINT_SAFE.match(part) and part not in _RESERVED for part in parts):
        return ".".join(parts)
    return quoted_table(db_table)
