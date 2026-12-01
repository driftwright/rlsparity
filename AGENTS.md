# rlsparity usage checklist

## What it checks

- The view runs with RLS bypassed; the policy runs with RLS enforced.
- A view that serves a row, id or write the policy hides is a **GAP** and fails the check.
- A view that hides what the policy allows is **STRICTER** and does not fail; a matching allow or deny is **OK**.

For a runnable end-to-end example and a five-minute walkthrough, see
[`examples/notes/`](examples/notes/) and the [Quickstart](README.md#quickstart-in-5-minutes).
To apply the same check to your own app, follow
[Start with your own project](README.md#start-with-your-own-project).

## Install and minimal setup

1. Install the plugin, pytest-django and the DRF extra if you use Django REST framework:

```bash
pip install rlsparity pytest-django
pip install "rlsparity[drf]"
```

2. Point `DATABASES` at PostgreSQL in your test settings, set `DJANGO_SETTINGS_MODULE` for pytest, and make the test connection user a PostgreSQL superuser. `ensure_roles` creates the two parity roles and needs that superuser.
3. Define the `context` callable. It is called as `context(cursor, user)` after switching role, and `user` is `None` for an anonymous principal. Apply a transaction-local setting:

```python
# myproject/rls.py
def set_context(cursor, user):
    cursor.execute(
        "SELECT set_config('app.user_id', %s, true)",
        ["" if user is None else str(user.pk)],
    )
```

4. Configure the plugin in the test settings. `allowed_statuses` and `denied_statuses` are optional; the values below are the defaults.

```python
# myproject/settings_test.py
from myproject.rls import set_context

RLSPARITY = {
    "context": set_context,
    "allowed_statuses": {200},
    "denied_statuses": {403, 404},
}
```

5. Add the `rls_roles` fixture. It calls `ensure_roles` and grants both roles the access they need. Roles and grants are transactional, so they roll back with the test.

```python
# conftest.py
import pytest
from django.db import connection
from rlsparity import ensure_roles


@pytest.fixture
def rls_roles(db):
    ensure_roles(connection)
    with connection.cursor() as cursor:
        cursor.execute(
            "GRANT USAGE ON SCHEMA public TO rlsparity_enforced, rlsparity_bypass"
        )
        cursor.execute("GRANT SELECT ON notes_note TO rlsparity_enforced")
        cursor.execute(
            "GRANT SELECT ON notes_note, auth_user TO rlsparity_bypass"
        )
```

The bypass role needs `SELECT` on every table the view reads; the enforced role needs `SELECT` on the checked table. Write cases also need the matching write grant on both roles. Call `missing_grants(connection, cases)` to print every missing statement as ready-to-run SQL, or `check_grants(connection, cases)` to raise `MissingGrants` with the whole list. Add `extra_tables=("notes_tag",)` for tables the view reads beyond the checked one.

## Running it

rlsparity is a pytest plugin. There is no separate command.

```bash
pytest
pytest -k parity
pytest --rlsparity-report=rlsparity-report.json
pytest --rlsparity-unused=myproject.urls
```

The report is written once at the end of the session, also when tests fail. Nothing is written without the option. The unused-candidate report is opt-in too: it is silent without the flag, and fails the run only with `--rlsparity-fail-on-unused` or `rlsparity_fail_on_unused`.

Exit codes are pytest's:

| code | meaning |
| --- | --- |
| 0 | all tests passed |
| 1 | at least one test failed; a GAP raises `ParityFailure`, and an errored case also fails |
| 2 | interrupted |
| 3 | internal error |
| 4 | usage error |
| 5 | no tests collected |

**STRICTER** alone does not change the exit code. It appears in the end-of-run `rlsparity` summary.

## Writing cases

Use the `rlsparity` fixture, or `rlsparity_api` for DRF. Declare only the cases you want checked.

```python
from notes.models import Note
from rlsparity import Case, ListCase, Principal, WriteCase

bob = Principal(bob_user, label="bob")

# One row in a detail view.
case = Case(principal=bob, url=f"/notes/{note.pk}/", model=Note, pk=note.pk)

# A list view; ids is a dotted path or a callable.
list_case = ListCase(principal=bob, url="/notes/", model=Note, ids="results.*.id")

# A write; operation defaults from the method.
write_case = WriteCase(
    principal=bob,
    url=f"/notes/{note.pk}/",
    model=Note,
    pk=note.pk,
    values={"title": "x"},
    method="PATCH",
    data={"title": "x"},
)
```

`cases_from_paths` can build `Case`, `ListCase` and `WriteCase` from a URL conf. Pass a `writes` mapping to get write cases, `infer_models=True` to take an unmapped model from the view class, and `next_url=` to attach it to each list case; you still hand the list to `check_all`.

```python
finding = rlsparity.check(case)        # one case; raises ParityFailure on a GAP
findings = rlsparity.check_all(cases)  # many cases; raises once at the end
```

`check` returns a `Finding`, a `ListFinding` or a `WriteFinding`. `check_all` accepts any mix of `Case`, `ListCase` and `WriteCase`.

## Read a finding and fix it

A GAP line names the request, the principal and the leaked row or ids:

```
GAP  GET /notes/1/leaky/  as bob
     view returned 200 with RLS bypassed; policy hides notes.Note.1 from bob under RLS
```

The view relies on RLS. Add the same ownership or visibility filter to the view queryset, then re-run:

```python
note = get_object_or_404(Note, pk=pk)  # before
note = get_object_or_404(Note, pk=pk, owner=request.user)  # after
```

For a list, add the policy condition to the queryset: `Note.objects.filter(owner=request.user)`.

A STRICTER line means the view hides rows the policy allows. The test does not fail. Decide which side is right: add the missing condition to the view, or change the policy if it is too broad.

## Precondition errors

Each of these is raised before the view is probed, so a fix is usually a setup change.

| error | meaning | fix |
| --- | --- | --- |
| `RoleHasBypassRLS` | `rlsparity_enforced` has `BYPASSRLS` | `ALTER ROLE rlsparity_enforced NOBYPASSRLS`, or call `ensure_roles`. |
| `RoleOwnsTable` | `rlsparity_enforced` owns the table, so RLS does not apply to it | `ALTER TABLE <table> OWNER TO <another role>`. |
| `RLSNotActive` | RLS is not active for the enforced role on the table | `ALTER TABLE <table> ENABLE ROW LEVEL SECURITY`. |
| `NegativeControlFailed` | `rlsparity_bypass` cannot see the table, or the declared row | `GRANT SELECT ON <table> TO rlsparity_bypass`; for a row, check that it exists and the `pk` is right. |
| `RoleMissingWriteGrant` | `rlsparity_enforced` lacks `INSERT`, `UPDATE` or `DELETE` | `GRANT <privilege> ON <table> TO rlsparity_enforced` (the bypass role needs it too). |
| `MissingGrants` | one or more grants are missing; the message lists every statement | Paste each `grant.sql`, or run `check_grants(connection, cases)`. |
| `PolicyUsesDatabaseUser` | a policy uses `current_user`, `session_user`, `current_role`, `session_role` or `user` | Rewrite the policy to read a session setting, and set it from `context`. |
| `PreconditionError`: role does not exist | the parity roles were never created | Call `ensure_roles(connection)` from the fixture. |
| `PreconditionError`: table does not exist | the checked table is absent | Create it, for example by running migrations, before the check. |

## Common surprises

- **Missing GRANT on a table the view also reads.** The helper knows the checked table, the user table and `extra_tables`. A join or lookup needs `extra_tables=("notes_tag",)`; otherwise the view errors and the case is reported as an error.
- **`force_authenticate` skips real auth classes under `rlsparity_api`.** A broken token parser is not found.
- **A policy using `current_user` is a hard error.** `SET ROLE` does not change `session_user`. Use a session setting applied through `context`.
- **Pagination without `next_url` checks page one only.** Pass `next_url=drf_next_url`, or your own callable, so later pages are read.
- **`values` in `WriteCase` must match what the view really writes.** If they differ, the policy is asked about the declared write, not the real one.
- **Only declared cases are checked.** An empty run proves nothing.

## Setups in real projects

Full examples are in the README sections named below.

- **Test connection is not a superuser.** `ensure_roles` needs a superuser. Use a
  second superuser connection once per session, then grant both parity roles to the
  app role. See "A test connection that is not a superuser".
- **Reuse real privileges.** `GRANT <app_role> TO rlsparity_enforced,
  rlsparity_bypass` makes the parity roles inherit the app's table privileges.
  Roles inherit privileges but not `SUPERUSER` or `BYPASSRLS`. A member of the
  table owner also bypasses RLS (`RLSNotActive`): grant a role that does not own
  the tables, or use `FORCE ROW LEVEL SECURITY`. See "Real application privileges".
- **Search and filter views.** A view that filters more strictly than the policy
  reports STRICTER for the rows its filter hides. That is not a failure and the exit
  code is unchanged. Check a filter-free URL. See "Search and filter views".
- **Several databases.** `ParityChecker(client, connections["other"], settings.RLSPARITY)`.
  The shipped fixtures use the default alias only.
- **Parallel workers.** Roles are cluster-wide. Create them once in a committed
  session fixture so per-test `ensure_roles` calls are read-only, or group the parity
  tests on one worker (`xdist_group`). See "Settings and roles" in the README.
