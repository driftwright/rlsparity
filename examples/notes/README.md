# Notes example

A small multi-tenant Django project for trying `rlsparity` without touching
your own code. Each user belongs to one tenant, and a PostgreSQL RLS policy
limits `notes_note` to the tenant in the `app.tenant_id` session setting.

Two views filter by tenant and match the policy. Two views do not filter at
all: they are deliberately leaky, so the GAP is visible.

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
parity roles. Point the example at it with these variables:

```bash
export RLSPARITY_DB_NAME=rlsparity_test
export RLSPARITY_DB_USER=postgres
export RLSPARITY_DB_PASSWORD=postgres
export RLSPARITY_DB_HOST=localhost
export RLSPARITY_DB_PORT=5432
```

The test run creates and drops `test_rlsparity_test`. If you prefer the
published package over a checkout, install `rlsparity` instead of `-e .`.

Run the four parity tests from the example directory:

```bash
cd examples/notes
python -m pytest -q
```

Expected summary: `2 gap, 0 stricter, 2 ok`. The leaky detail and leaky list
checks raise `ParityFailure`, which the tests assert, so the suite itself
passes. The correct detail and list checks report OK.

To inspect the schema by hand, run the migrations with
`python manage.py migrate`. Use a database you are happy to change.
