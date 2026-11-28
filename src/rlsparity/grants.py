"""Build the GRANT statements a parity run needs."""

from dataclasses import dataclass

from psycopg import sql

_KIND_KEYWORDS = {"schema": "SCHEMA", "sequence": "SEQUENCE"}
_KINDS = {"schema", "table", "sequence"}


def _grant_sql(role, privilege, kind, name):
    """Build one GRANT statement with quoted identifiers."""
    if kind not in _KINDS:
        raise ValueError(f"unsupported grant kind: {kind!r}")

    target = sql.Identifier(*name.split("."))
    keyword = _KIND_KEYWORDS.get(kind)
    if keyword is None:
        statement = sql.SQL("GRANT {} ON {} TO {}").format(
            sql.SQL(privilege), target, sql.Identifier(role)
        )
    else:
        statement = sql.SQL("GRANT {} ON {} {} TO {}").format(
            sql.SQL(privilege), sql.SQL(keyword), target, sql.Identifier(role)
        )
    return statement.as_string(None)


@dataclass(frozen=True)
class Grant:
    """A missing grant for one role on a schema, table or sequence.

    ``kind`` is ``"schema"``, ``"table"`` or ``"sequence"``. Table and
    sequence names may be schema-qualified.
    """

    role: str
    privilege: str
    kind: str
    name: str

    @property
    def sql(self):
        """Return the GRANT statement with quoted identifiers."""
        return _grant_sql(self.role, self.privilege, self.kind, self.name)
