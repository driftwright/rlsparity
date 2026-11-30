# Notes example

A small multi-tenant Django project for trying `rlsparity` without touching
your own code. Each user belongs to one tenant, and a PostgreSQL RLS policy
limits `notes_note` to the tenant in the `app.tenant_id` session setting.

Two views filter by tenant and match the policy. Two views do not filter at
all: they are deliberately leaky, so the GAP is visible. Alice (acme) and bob
(bravo) each have a note the other may not see, so the fixture includes rows
that must be rejected as well as rows that must be accepted.

## Run it

From the repository root, create a virtual environment and install the plugin
in editable mode with pytest-django:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e . pytest-django
```

You need a running PostgreSQL server and a role that can create databases and
roles. The user must be a superuser because `ensure_roles` creates the two
parity roles.

### Start PostgreSQL with Compose

If you do not have a local server, start one from the repository root:

```bash
docker compose -f examples/notes/compose.yaml up -d --wait
```

The Compose file starts only PostgreSQL, publishes host port 54321 to container
port 5432, and creates a database named `rlsparity_test`. Export the matching
connection variables:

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
`pip install -e . pytest-django` are unchanged. Docker Desktop runs the same
Compose command from the repository root. Set the Compose values with `$env:`
assignments:

```powershell
.venv\Scripts\Activate.ps1

docker compose -f examples/notes/compose.yaml up -d --wait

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

The test run creates and drops `test_rlsparity_test`. If you prefer the
published package over a checkout, install `rlsparity` instead of `-e .`.

Run the six parity tests from the example directory:

```bash
cd examples/notes
python -m pytest -v
```

The run ends with:

```
12 cases checked: 4 gap, 0 stricter, 8 ok, 0 errored
RESULT  KIND    METHOD  URL                PRINCIPAL  VIEW           POLICY
GAP     detail  GET     /notes/1/leaky/    bob        allowed (200)  hidden
OK      detail  GET     /notes/3/correct/  bob        denied (404)   hidden
OK      detail  GET     /notes/5/leaky/    alice      allowed (200)  visible
GAP     detail  GET     /notes/6/leaky/    alice      allowed (200)  hidden
GAP     detail  GET     /notes/5/leaky/    bob        allowed (200)  hidden
OK      detail  GET     /notes/6/leaky/    bob        allowed (200)  visible
OK      detail  GET     /notes/7/correct/  alice      allowed (200)  visible
OK      detail  GET     /notes/8/correct/  alice      denied (404)   hidden
OK      detail  GET     /notes/7/correct/  bob        denied (404)   hidden
OK      detail  GET     /notes/8/correct/  bob        allowed (200)  visible
GAP     list    GET     /notes/leaky/      bob        2 ids          1 id
OK      list    GET     /notes/correct/    bob        1 id           1 id
6 passed in 0.50s
```

Four cases are GAP because the leaky views serve a forbidden row or leaked
list ids. Eight are OK, including the correct views that hide the other
tenant's note. The leaky checks raise `ParityFailure`, which the tests assert,
so the suite itself passes.

Note ids can differ on a reused test database. To see the same ids, run against
a fresh database with `python -m pytest -v --create-db`.

### Check for unused URL-conf candidates

To list routes that no checked case used, run the same tests with the
`--rlsparity-unused` option:

```bash
python -m pytest -v --rlsparity-unused=notes.views
```

`notes.views` is the example's `ROOT_URLCONF`. The example checks every route
in it, so the unused report is empty. Add `--create-db` if you are matching the
documented ids. The locked summary and the last line are:

```
12 cases checked: 4 gap, 0 stricter, 8 ok, 0 errored
...
Unused URL-conf candidates (0):
```

To inspect the schema by hand, run the migrations with
`python manage.py migrate`. Use a database you are happy to change.
