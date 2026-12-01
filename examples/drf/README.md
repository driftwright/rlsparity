# Django REST framework example

A small two-tenant Django + DRF project for trying `rlsparity_api`, `drf_ids`,
`drf_next_url` and `WriteCase` without touching your own code. Alice belongs to
acme and bob belongs to bravo. A PostgreSQL RLS policy limits `api_note` to the
tenant in the `app.tenant_id` session setting.

Two viewsets serve notes. The correct one filters by the request user's tenant
and assigns that tenant and author on create. The leaky one does neither: it
returns and writes every row, relying on RLS that the check bypasses. Alice has
three notes and bob has one, so the leaky list leaks bob's id on page two after
`drf_next_url` follows the pagination link. Without `next_url` the check reads
page 1 only: it hides alice's third note, reports STRICTER and misses bob's
leaked row on page 2.

## Run it

From the repository root, create a virtual environment and install the plugin
with the DRF extra and pytest-django:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[drf]" pytest-django
```

You need a running PostgreSQL server and a role that can create databases and
roles. The user must be a superuser because `ensure_roles` creates the two
parity roles.

### Start PostgreSQL with Compose

If you do not have a local server, start one from the repository root:

```bash
docker compose -f examples/drf/compose.yaml up -d --wait
```

The Compose file starts only PostgreSQL, publishes host port 54321 to container
port 5432, and creates a database named `rlsparity_test`. It is the same
database as the notes example, so do not start both Compose files at once.
Export the matching connection variables:

```bash
export RLSPARITY_DB_NAME=rlsparity_test
export RLSPARITY_DB_USER=postgres
export RLSPARITY_DB_PASSWORD=postgres
export RLSPARITY_DB_HOST=127.0.0.1
export RLSPARITY_DB_PORT=54321
```

### Windows

Use PowerShell on Windows. Create the environment as above and activate it with
`.venv\Scripts\Activate.ps1`; `python -m venv .venv` and
`pip install -e ".[drf]" pytest-django` are unchanged. Docker Desktop runs the
same Compose command from the repository root. Set the Compose values with
`$env:` assignments:

```powershell
.venv\Scripts\Activate.ps1

docker compose -f examples/drf/compose.yaml up -d --wait

$env:RLSPARITY_DB_NAME = "rlsparity_test"
$env:RLSPARITY_DB_USER = "postgres"
$env:RLSPARITY_DB_PASSWORD = "postgres"
$env:RLSPARITY_DB_HOST = "127.0.0.1"
$env:RLSPARITY_DB_PORT = "54321"
```

The peer-authentication path below (leave `RLSPARITY_DB_USER`,
`RLSPARITY_DB_PASSWORD`, `RLSPARITY_DB_HOST` and `RLSPARITY_DB_PORT` unset) is
Unix-only. On Windows, set all five variables for Compose or a
password-authenticated local server.

### Use an existing server

If your server uses peer authentication and has a database named
`rlsparity_test`, leave `RLSPARITY_DB_USER`, `RLSPARITY_DB_PASSWORD`,
`RLSPARITY_DB_HOST` and `RLSPARITY_DB_PORT` unset (or empty). That is the
example's default. When the database has another name, set only
`RLSPARITY_DB_NAME`:

```bash
export RLSPARITY_DB_NAME=your_database_name
```

For a password-authenticated server, such as a local `postgres` role, set all
five variables instead. A typical local server listens on 127.0.0.1:5432; the
Compose database from the section above uses 54321:

```bash
export RLSPARITY_DB_NAME=rlsparity_test
export RLSPARITY_DB_USER=postgres
export RLSPARITY_DB_PASSWORD=postgres
export RLSPARITY_DB_HOST=127.0.0.1
export RLSPARITY_DB_PORT=5432
```

The test run creates and drops `test_rlsparity_test`.

Run the example tests from the example directory:

```bash
cd examples/drf
python -m pytest -v
```

The run ends with:

```
10 cases checked: 4 gap, 1 stricter, 5 ok, 0 errored
RESULT    KIND          METHOD  URL                     PRINCIPAL  VIEW           POLICY
GAP       list          GET     /api/notes-leaky/       alice      4 ids          3 ids
STRICTER  list          GET     /api/notes-leaky/       alice      2 ids          3 ids
OK        list          GET     /api/notes-correct/     alice      3 ids          3 ids
GAP       detail        GET     /api/notes-leaky/16/    alice      allowed (200)  hidden
OK        detail        GET     /api/notes-correct/20/  alice      denied (404)   hidden
OK        detail        GET     /api/notes-correct/17/  alice      allowed (200)  visible
GAP       write:update  PATCH   /api/notes-leaky/24/    alice      allowed (200)  denied
OK        write:update  PATCH   /api/notes-correct/25/  alice      allowed (200)  allowed
GAP       write:insert  POST    /api/notes-leaky/       bob        allowed (201)  denied
OK        write:insert  POST    /api/notes-correct/     bob        allowed (201)  allowed
STRICTER  GET /api/notes-leaky/  as alice
          view returned 200 with RLS bypassed; policy allows omitted ids [7] to alice under RLS; those ids may be on a later page; pass next_url to check them
9 passed in 0.79s
```

The list checks follow DRF pagination. With `drf_next_url`, the leaky list is a
GAP because page 2 includes bob's note; it has four view ids and three visible
ids. The same list without `next_url` reads page 1 only, where alice's third
note is hidden, so it reports STRICTER and does not fail; bob's leaked row on
page 2 is missed. The correct list returns all three of alice's notes. The write
checks cover both a rejected row and an accepted row. Four cases are GAP because
the leaky viewset serves or writes a forbidden row; the tests assert
`ParityFailure` for those cases, so the suite itself passes.

Note ids can differ between runs and on a reused test database, because the
sequence is not rolled back with each test. To force a fresh database and see
the same ids as above, run `python -m pytest -v --create-db`.

### Check for unused URL-conf candidates

To list routes that no checked case used, run the same tests with the
`--rlsparity-unused` option:

```bash
python -m pytest -v --rlsparity-unused=drfsite.urls
```

`drfsite.urls` is the example's `ROOT_URLCONF`. The example checks every route:
the list, detail and write cases share those URLs, so the unused report is
empty. Add `--create-db` if you are matching the documented ids. The locked
summary and the last line are:

```
10 cases checked: 4 gap, 1 stricter, 5 ok, 0 errored
...
Unused URL-conf candidates (0):
```

### Build cases from the URL conf

`path_cases/` is outside `tests/`, so the default run above still collects only
`tests/`. Run the case-builder example separately:

```bash
python -m pytest -v path_cases
```

`cases_from_paths("drfsite.urls", ..., infer_models=True)` reads each view's
`model` or `queryset.model` without calling `get_queryset`. The correct viewset
sets `model = Note` for that reason. The builder does not set `next_url`, so the
test attaches `drf_next_url` to each `ListCase` after building. The run ends
with:

```
6 cases checked: 2 gap, 0 stricter, 4 ok, 0 errored
```

To inspect the schema by hand, run the migrations with
`python manage.py migrate`. Use a database you are happy to change.
