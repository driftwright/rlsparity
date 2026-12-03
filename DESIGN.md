# rlsparity: design

Status: the approach and known limits below still apply. The library, the public
examples and the CI workflow described in the README now exist. A first opt-in
helper can list URL-conf candidates, and an opt-in builder can turn them into
cases when the caller supplies principals and a model/pk/ids mapping. A fixture
can opt in to having the plugin collect and run those cases; guessing principals
remains future work. The opt-in
unused-candidate report names those candidates, and
[Start with your own project](README.md#start-with-your-own-project)
walks through it.

## Problem

Apps that use PostgreSQL row-level security (RLS) as a second layer have two places
that decide who may see a row: the Django view (or serializer, queryset, permission
class) and the RLS policy. They are written at different times, in different
languages, by possibly different people. They drift.

The dangerous drift is when the view is **weaker** than the policy. Example, with
made-up names:

```python
# view: any logged-in user may open a photo whose owner is active
photo = get_object_or_404(Photo, pk=pk, owner__is_active=True)
```

```sql
-- policy: the owner, or anyone if visibility = 'public',
-- or a contact of the owner if visibility = 'contacts'
CREATE POLICY photo_read ON photo FOR SELECT USING (...);
```

A logged-in stranger requesting a `contacts` photo gets a 404 in production,
because RLS filters the row out. The view never decided that. With RLS off (a
superuser script, a wrong role, a test database set up as the table owner) the same
request returns 200. No test fails, because the test database usually bypasses RLS
while production enforces it, so neither environment exercises the gap.

The mirror case (view stricter than the policy) is not a leak, but it is often a
bug: the feature silently does less than the policy allows.

## Prior art and what is missing

| Tool | What it covers | Gap for this problem |
|---|---|---|
| [pgrls](https://github.com/pgrls/pgrls) | Static lint of policies (68 rules), Z3 tenant-isolation proof, pytest plugin for SQL-level RLS tests, policy diff | Works at the SQL layer. Never looks at what a Django view returns. |
| [Supabase splinter](https://github.com/supabase/splinter) | SQL lints: RLS disabled, `USING (true)`, missing policies | Policy hygiene only. |
| [pgTAP RLS tests](https://supabase.com/docs/guides/database/postgres/testing-row-level-security) | Hand-written SQL assertions per role | No application layer. |
| [django-rls](https://github.com/kdpisda/django-rls), [django-boundary](https://github.com/icvoss/django-boundary) | Define policies from Django, set session context, multi-tenancy | Generate and run RLS. Do not compare it with the view logic. |
| [authzprobe](https://github.com/gl1tchdust/api-authz-testing-playbook), Autorize, RoleBreaker | Black-box HTTP access matrices, user A vs user B | Compare principals with each other, not application logic with the database policy. No notion of RLS. |

Nobody checks the seam: "does the view, taken alone, enforce what the policy
enforces?" That is the whole scope of this project.

## Approach

Considered:

- **Static**: read `pg_policies` and migrations, read view code, compare. Rejected for
  the MVP. Policies are arbitrary SQL (subqueries, functions), views are arbitrary
  Python (querysets, permission classes, helpers). A faithful static comparison is a
  research project and would produce either noise or silence.
- **Differential (chosen)**: ask the real database and the real view, and compare
  the answers. The database already knows how to evaluate its own policies, and
  Django already knows how to run its own views. We only orchestrate.

For every declared case (principal, endpoint, row), inside one test transaction:

1. **Seed** rows as the test connection's normal (privileged) user.
2. **Policy probe**: switch to `rlsparity_enforced` (`SET LOCAL ROLE`, a role without
   `BYPASSRLS`, not the table owner), apply the principal's session context
   (for example `set_config('app.user_id', ...)`), and check whether the row is
   visible with a direct query on the model's table.
3. **View probe**: switch to `rlsparity_bypass` (a role with `BYPASSRLS`), apply the
   same context, request the endpoint through Django's test client as that
   principal, and classify the response (allowed or denied).
4. **Compare** and report.

| View (RLS bypassed) | Row visible under RLS | Verdict |
|---|---|---|
| allowed | no | **GAP**: the view relies on RLS. Fails the test. |
| denied | yes | **STRICTER**: view hides what policy allows. Reported, not failed by default. |
| allowed | yes | ok |
| denied | no | ok |

Precondition checks (a failed precondition is an error, never a pass):

- the row exists when seen by the bypass role (negative control),
- `row_security_active(table)` is true for the enforced role,
- the enforced role really has no `BYPASSRLS` and does not own the table.

This also catches the quiet failure where a test passes only because the connection
was a superuser.

Why a pytest plugin: it runs in the user's existing suite and fixtures, inside
`TestCase`/`pytest-django` transactions, so no extra database or process is needed.

### User-facing shape (sketch, will change)

```python
# conftest.py
from rlsparity import Principal, Case

def set_context(cursor, user):
    cursor.execute("SELECT set_config('app.user_id', %s, true)", [str(user.pk)])

RLSPARITY = dict(context=set_context, allowed_statuses={200}, denied_statuses={403, 404})

def test_photo_detail_parity(rlsparity, alice, bob, photo_of_alice):
    rlsparity.check(
        Case(principal=Principal(bob, label="bob"), url=f"/photos/{photo_of_alice.pk}/",
             model=Photo, pk=photo_of_alice.pk)
    )
```

`check` raises with a message such as:

```
GAP  GET /photos/12/  as bob
     view returned 200 with RLS bypassed; policy hides photo.12 from bob under RLS
```

## Scope

### MVP

- PostgreSQL only, Django >= 4.2, pytest.
- Read access (GET) on a single object endpoint, plus list endpoints compared by the
  set of ids returned.
- Write access (POST, PUT, PATCH, DELETE) on a single object, compared with the
  matching INSERT, UPDATE or DELETE policy, including `WITH CHECK`.
- Principals are Django users (or anonymous); session context via a user-supplied
  callable.
- Explicitly declared cases. No discovery.
- Roles and grants are created by a helper the user calls from a fixture.

### Not in the MVP

- Automatic enumeration of URLs and objects.
- Policies that depend on `current_user` instead of session settings.
- Any static analysis.

### Known limits

- It proves nothing about cases you do not declare. It is a regression net, not a
  verifier.
- Only observable outputs are compared: status class and returned ids. A view that
  returns the row's existence through a side channel is not detected.
- `SET ROLE` does not change `session_user`; policies written against
  `session_user` need a different setup.

## Implementation plan

Each step is meant to stay under about 250 changed lines and five files.

1. **Package skeleton.** `src/rlsparity/` with `__init__`, `plugin` (registers the
   fixture), the `Principal` and `Case` dataclasses, a smoke test, and the Postgres
   test settings.
2. **Roles.** `roles.py`: create/grant helper for the enforced and bypass roles;
   context manager `as_role(connection, role, context, user)` using `SET LOCAL ROLE`.
   Tests against a real database.
3. **Preconditions.** `preconditions.py`: checks for `BYPASSRLS`, ownership,
   `row_security_active`, and the negative control; clear error types.
4. **Policy probe.** `probes.py`: `row_visible(model, pk, principal)` under the
   enforced role; list variant returning visible ids.
5. **View probe.** `probes.py`: request via the test client as the principal under
   the bypass role; classify by configured status sets; list variant extracts ids
   through a user-supplied callable.
6. **Comparison.** `compare.py`: `Finding` dataclass and the verdict table above,
   pure functions, table-driven tests.
7. **Fixture and report.** `plugin.py`: the `rlsparity` fixture with `check` and
   `check_all`, failure messages, optional summary at the end of the run.
8. **Public examples.** `examples/notes/` is a plain Django app with a leaky view
   and a correct view; `examples/drf/` covers DRF list pagination, writes and the
   STRICTER paginated-list case. `tests/demo/` is the internal end-to-end test
   suite.
9. **CI and docs.** GitHub Actions with a PostgreSQL service for Django 4.2, 5.2
   and 6.1, and Python 3.10 to 3.13 (Django 6.1 needs Python 3.12 or later);
   usage section in the README.

After the MVP: an opt-in `discover_paths` helper lists URL-conf candidates, and
the opt-in unused-candidate report names the candidates no declared case covered.
See [Start with your own project](README.md#start-with-your-own-project).
Automatic registration and a broader URL inventory are still future work; see
[First cut of case construction from discovered paths](#first-cut-of-case-construction-from-discovered-paths)
for the builder that turns candidates into cases.

## First cut of case construction from discovered paths

Automatic pytest collection of every route is still out of scope: a case without
a declared principal or model would either be skipped silently or, worse, hit a
URL with no session context. The first cut is only a builder.

`cases_from_paths` takes a URL conf (or a sequence of `PathCandidate`s) plus the
principals, models and row identities the caller already knows. It returns
`Case` and `ListCase` objects, which the caller still passes to `check` /
`check_all`. It does not register tests, request URLs, or invent a principal.
With a `writes` mapping it also emits `WriteCase` objects. Models come from the
caller's mapping or, with `infer_models=True`, from a view class's `model` or
`queryset.model`; failed inference is skipped.

- A model is resolved by candidate name, then route, then view; with
  `infer_models=True` an unmapped candidate reads the view class's `model` or
  `queryset.model` without instantiating it. Unmapped or uninferable candidates
  are skipped. Detail candidates need `pks` and list candidates need `ids`;
  incomplete candidates are skipped, never probed. Their reasons, like failed
  inference, can be reported through `skipped`. An optional `next_url` is
  attached to every `ListCase` so paginated lists can follow later pages.
- Writes are opt-in through `writes`, looked up the same way. Each entry is a
  dict or list of dicts declaring `method`, `values`, `data` and optionally
  `operation`; inserts need `values` and `pk=None`, updates/deletes reuse `pks`.
- `kind == "other"` routes only become `WriteCase`, never `Case` / `ListCase`.
  Format-suffix routes (`.<format>`) are skipped; a detail `/notes/{pk}/`
  template is formatted with each pk, and other placeholders stay skipped.
- Admin and static prefixes from `DEFAULT_UNUSED_IGNORES` are skipped, plus any
  `ignore` prefixes the caller adds. Existing checks, verdicts and the
  unused-candidate report are unchanged when the helper is not used.

First cut of implicit collection: overriding the `rlsparity_collection` fixture
with `source`, `principals` and optional `cases_from_paths` keywords makes the
plugin add one item that builds the cases at test runtime and passes them to
`check_all`. Without the override no item is added, and missing or empty
`principals`/`source` skips the item without reading the source. The spec can
name an optional `checker`, such as `rlsparity_api` or a custom
`ParityChecker`; without it the plugin uses the `rlsparity` fixture. Guessing
principals remains future work.
Failing the run on leftover unused routes is available
via `--rlsparity-fail-on-unused`.
