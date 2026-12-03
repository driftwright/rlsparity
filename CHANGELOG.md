# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.7.0] - 2026-12-03

### Added

- `cases_from_paths` collects incomplete-construction reasons in `skipped` when a
  candidate has a model but is missing `ids` or `pks`, or cannot be formatted.
- The opt-in `rlsparity_collection` fixture lets the plugin collect cases from
  declared principals and a URL conf or `PathCandidate` list, then run them
  through `check_all`; without an override no test is added. The spec can pass
  `checker` to use `rlsparity_api` or a custom `ParityChecker` instead of the
  `rlsparity` fixture.

## [0.6.0] - 2026-12-01

### Added

- The DRF example has a short `path_cases` run that builds cases with
  `infer_models=True`.
- `cases_from_paths` accepts an optional `next_url` and attaches it to each
  `ListCase`.

## [0.5.0] - 2026-12-01

### Added

- `cases_from_paths` can infer a model from a view class with opt-in `infer_models=True`
  and report skipped inference reasons through `skipped`.

### Changed

- Unused stubs fill `model=` from the view class when it can be inferred, and print
  a `models=` snippet for inferred other routes.

## [0.4.1] - 2026-12-01

### Changed

- Unused stubs for `other` routes now print `WriteCase` and a `writes=` snippet.

## [0.4.0] - 2026-12-01

### Added

- `cases_from_paths` accepts an opt-in `writes` mapping and builds `WriteCase` for writes.

## [0.3.3] - 2026-12-01

### Added

- `--rlsparity-fail-on-unused` and the `rlsparity_fail_on_unused` ini option
  fail the run when the unused-candidate report still lists candidates.

## [0.3.2] - 2026-11-30

### Added

- Opt-in `rlsparity.discover.cases_from_paths` builds `Case` / `ListCase` from URL-conf candidates
  when the caller supplies principals and a model / pk / ids mapping; it skips
  unmapped or incomplete candidates and does not register tests or request URLs.

### Documentation

- The README documents pinning the reusable workflow to `@v0.3.1` as well as `@main`.

## [0.3.1] - 2026-11-30

### Added

- `--rlsparity-all` includes OK cases in the end-of-run summary table without
  enabling pytest's verbose test listing.
- The `rlsparity_all` ini option turns on OK rows from `pytest.ini` or
  `[tool.pytest.ini_options]`, like `--rlsparity-all`.
- `--rlsparity-fail-on-stricter` fails the run when any STRICTER case was
  recorded.
- The `rlsparity_fail_on_stricter` ini option does the same from `pytest.ini`
  or `[tool.pytest.ini_options]`.
- The `rlsparity_report` ini option writes the JSON report to a path, and the
  end-of-run summary names the file.
- A reusable GitHub Actions workflow (`.github/workflows/rlsparity.yml`) runs the
  checks against a Postgres service and uploads the JSON report.
- PyPI classifiers list the tested Python versions (3.10–3.13) and Django
  versions (4.2, 5.2 and 6.1).
- A runnable Django REST framework example under `examples/drf/` covers
  paginated list checks, writes and a leaky versus a correct viewset. It also
  shows a STRICTER paginated list check without `next_url`.
- The opt-in `rlsparity.discover.discover_paths` helper lists URL-conf patterns,
  names and likely kinds without registering cases or requesting URLs.
- `PathCandidate.view` is the dotted path of the callback, with a class-based
  view reported as its class rather than `as_view`.
- An opt-in end-of-run report lists unused URL-conf candidates, enabled by `--rlsparity-unused` / `rlsparity_unused`.
- `--rlsparity-unused-stubs` / `rlsparity_unused_stubs` print copy-paste
  `Case` / `ListCase` stubs for unused URL-conf candidates when the unused
  report is already on; they are not registered or run.
- When a JSON report is also written, it includes the same unused URL-conf candidates under `unused`; the key is absent when the check is off.

### Changed

- `rlsparity.discover` now treats `<path:...>` converters as matching one or
  more path segments in unused-candidate checks, while other converters still
  match one segment.
- The opt-in unused-candidate terminal report now shows each candidate's
  dotted view path after its kind, route and name.
- `rlsparity.discover` now strips the anchors on joined `re_path()` / router
  patterns and rewrites named groups such as `(?P<pk>[^/.]+)` to `<pk>`, so
  concrete URLs match unused-candidate routes and `kind` follows the same
  path-shape rules as `path()`.
- `rlsparity.discover` now shows DefaultRouter-style format-suffix routes as
  `.<format>` and counts them as used when the unsuffixed base URL was checked.
- `rlsparity.discover` now lists `i18n_patterns` candidates without a language
  prefix, and unused-candidate matching accepts a used URL whose leading
  segment is a language in `settings.LANGUAGES`.
- STRICTER list messages now hint that omitted ids may be on a later page when
  no `next_url` callback was passed.
- The DRF example documents `--rlsparity-unused=drfsite.urls` and its empty
  unused-candidate report, and the DRF Compose CI job checks both locked lines.

### Documentation

- `DESIGN.md` and `AGENTS.md` now point at the README "Start with your own
  project" path and the `--rlsparity-unused` flag.
- The README has a "Start with your own project" path from install and roles
  through one hand-written `Case` to `--rlsparity-unused`.
- The notes example documents `--rlsparity-unused=notes.views` and its empty
  unused-candidate report, and the Compose CI job checks both locked lines.
- The README documents `discover_paths` as a candidates-from-a-URL-conf helper,
  and `DESIGN.md` notes that this opt-in sliver exists without auto-registration.

- Updated the `examples/drf` STRICTER samples for the new list hint and fixed
  the CI matrix Django versions in `DESIGN.md`.

- The Quickstart and the notes example document Windows PowerShell setup,
  including activation and `$env:` connection variables for Compose.
- The README JSON report sample now comes from a real run of `examples/drf`.
- The README GAP samples now point at `examples/notes` and `examples/drf`, with
  real messages and model labels from a fresh `--create-db` run.
- The README reusable workflow section shows a complete caller workflow and
  documents its report location, inputs and DRF install example.
- The README list STRICTER sample now comes from `examples/drf`, and `DESIGN.md`
  describes the public examples instead of presenting `tests/demo` as the demo.

## [0.3.0] - 2026-11-30

### Added

- The package now ships type information (`py.typed`) and is checked with mypy,
  which CI now runs on every pull request.
- `case_matrix` builds a detail case for every principal and row.

### Changed

- The end-of-run summary shows a table of non-OK cases, or all cases with `-v`.
- Each role switch issues one fewer database round trip: `as_role` now checks
  the transaction state from the Django connection instead of re-reading
  `current_user`, which removes four statements from a detail check.
- `check_all` runs the table-level preconditions once per table and database,
  which removes about eight statements from every further case on the same table.

### Testing

- Property-based tests cover the verdict logic (truth table, swap symmetry,
  list-versus-detail consistency, report counts).
- CI runs the notes example through the documented Compose file and checks the
  expected end-of-run summary line.
- CI also runs the test suite on Django 6.1.

### Documentation

- Add a runnable multi-tenant notes example under `examples/notes/` and a
  "Quickstart in 5 minutes" section that installs the plugin, runs the
  example, and shows a GAP and an OK.
- The Quickstart and the notes example now include Compose instructions and
  the real end-of-run summary (4 gap, 8 ok).
- Add GitHub issue templates for bug reports and usage questions.

## [0.2.1] - 2026-11-29

### Added

- `ParityChecker` is exported from the package top level, and the README has a
  "Multiple databases" section showing how to check a model on a non-default
  connection alias. The `rlsparity` and `rlsparity_api` fixtures still use the
  default alias only.

### Fixed

- `ensure_roles` now reads `pg_roles` and `pg_auth_members` and only creates,
  alters or grants what is missing, so a correct committed setup issues no write
  statements. A concurrent `CREATE ROLE` no longer fails with
  `duplicate_object`. Because the roles are cluster-wide, the README now
  explains how to create them once in a committed setup or keep parallel
  `pytest-xdist` workers from contending.
- The "table does not exist" precondition error now names the database alias it
  looked on, which points at the right connection for multi-database projects.
- Models with a composite primary key now fail with a clear precondition error
  that names the table and says composite primary keys are not supported,
  instead of raising a `TypeError` from the precondition checks or the policy
  probes.
- Preconditions now fail when `rlsparity_bypass` lacks `BYPASSRLS`, and check
  `SELECT` and write grants for both parity roles. A missing probe-role grant
  is reported with the exact `ALTER ROLE` or `GRANT` instead of a raw database
  permission error.
- A table owned by the enforced role now passes the preconditions when it has
  `FORCE ROW LEVEL SECURITY`; without FORCE the error names both fixes.
- Models that point at a view or materialized view now raise a clear error that
  RLS belongs on the underlying table, instead of an impossible `ALTER TABLE`
  hint.
- When RLS is enabled but not active for the enforced role, the error points at
  the role attributes or the table owner rather than suggesting `ENABLE ROW
  LEVEL SECURITY`.
- Schema-qualified, Django-quoted and mixed-case `db_table` names now work in
  the policy probes and precondition checks, including the SQL in fix hints.
- Schema-qualified, Django-quoted and mixed-case `db_table` names now produce
  valid `GRANT` SQL, and grant checks look tables and sequences up without a
  catalog error.

### Documentation

- The README covers a non-superuser test connection and granting real
  application privileges to the parity roles.
- The README covers STRICTER findings from search and filter views.
- The `RLSNotActive` message now names membership of the table owner as a cause.

## [0.2.0] - 2026-11-29

### Added

- `ListCase`: check a list endpoint by comparing the row ids it returns with the
  ids the policy allows. `ids` is a dotted JSON path or a callable.
- `ListFinding` and `compare_ids`: the view and visible id sets, the leaked and
  omitted ids, and the GAP, STRICTER or OK verdict.
- `check` and `check_all` accept `Case` and `ListCase` in one run.
- `WriteCase`: check a create, update or delete endpoint against the write
  policy, including `WITH CHECK`.
- `WriteFinding` and `compare_write`: the view and policy outcomes and the same
  GAP, STRICTER or OK verdict as reads.
- `write_allowed`: replay the single INSERT, UPDATE or DELETE under the enforced
  role in a savepoint that is always rolled back.
- `check_write_privilege` and `RoleMissingWriteGrant`: catch a missing write
  grant up front instead of reading it as a policy rejection.
- `check` and `check_all` accept `WriteCase` alongside `Case` and `ListCase`.
- `check_preconditions` no longer needs a `pk`. Without one it runs the
  table-level checks and skips the per-row control.
- `Grant`, `missing_grants` and `check_grants`: report every GRANT the two
  parity roles still need as ready-to-run SQL, deduplicated and in a stable
  order. Nothing is executed.
- `MissingGrants`: a `PreconditionError` that lists every missing statement, one
  per line, ready to paste. `ParityChecker.missing_grants` uses the checker's
  connection.
- `--rlsparity-report=PATH`: write a machine-readable JSON report at the end of
  the session, also when tests failed. Nothing is written without the option.
- `build_report` and `write_report`: the pure report builder and the UTF-8 writer,
  plus `SCHEMA_VERSION` for the versioned schema.
- A "JSON report and CI" section in the README with a real report example and a
  GitHub Actions workflow that uploads the report as an artifact.
- `rlsparity[drf]`: an optional extra for Django REST framework support.
  `djangorestframework>=3.14` is the floor, and core never imports it.
- `rlsparity.drf` with `drf_ids`, `drf_next_url` and `api_parity_checker`.
  `drf_ids` reads ids from a top-level JSON list or a `results` envelope.
  `drf_next_url` reads `next` and keeps only the path and query.
- The `rlsparity_api` fixture: the same `ParityChecker` built on
  `rest_framework.test.APIClient`.
- `ListCase.next_url` and the `next_url` argument of `probe_view_ids`: follow
  pages as the same principal and merge their ids, with a hard cap of 100 pages.
- A "Django REST framework" section in the README with setup, a real GAP example
  and the adapter limits.

### Changed

- View probes call `force_authenticate` when the client has it, so API clients
  reach token and JWT views without the real authentication classes. Session
  login still runs alongside it.
- Under `rlsparity_api` the default statuses are allowed `{200, 201, 202, 204}`
  and denied `{401, 403, 404}`. A 401 from a token, JWT or Basic view is denied
  instead of unclassified. Explicit `RLSPARITY` settings still win.

## [0.1.0] - 2026-11-28

First usable release. This is an early alpha: install it with
`pip install rlsparity`, and expect the API to change before 1.0.

### Added

- A pytest plugin that compares a Django view with PostgreSQL RLS. The view runs
  with RLS bypassed, the policy runs with RLS enforced. A view that returns a row
  the policy hides is a **GAP** and fails the test; a view stricter than the
  policy is reported as **STRICTER** but does not fail.
- `ensure_roles`, `Principal` and `Case`, plus the `rlsparity` fixture with
  `check` for a single case and `check_all` for several.
- A session-setting `context` callable, applied after switching roles, so policies
  can key on the current principal instead of the database user.
- `PolicyUsesDatabaseUser`: a precondition error when a policy uses `current_user`
  or `session_user`. This inspects the policy expression only, not functions the
  policy calls.
- View probes for GET, POST, PUT, PATCH and DELETE, selected with `Case.method`
  and an optional `Case.data`. Non-GET requests are rolled back.
- A demo notes app under `tests/demo/` with a deliberately leaky view and
  end-to-end parity tests.

### Changed

- Policy comparison is still SELECT visibility of the named row, not `WITH CHECK`
  or insert, update and delete policies. Write-policy coverage is not claimed.
- Precondition checks run before each comparison, and the end-of-run summary now
  includes errored cases alongside GAP and STRICTER findings.
- CI runs `ruff check` and `ruff format --check` with a pinned ruff.

### Fixed

- The plugin registers once when it is already installed.
- The test client is logged out after every case, including failures, so no case
  inherits the previous principal's session.
