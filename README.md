# rlsparity

> **Status: early work in progress.** The design is written down, the code is not
> there yet. Nothing is on PyPI. Expect everything to change.

Many Django apps use PostgreSQL row-level security (RLS) as a second layer behind
their own permission checks. That works until the two layers disagree: a view
checks "logged in and owner", the RLS policy also checks a visibility flag and a
relationship, and nobody notices because RLS quietly hides the difference. Turn RLS
off (a superuser connection in a script, a misconfigured role, a migration) and the
view serves rows it never should have.

`rlsparity` is a pytest plugin that makes that gap visible. For each
(user, endpoint, row) you declare, it asks the same question two ways:

1. What does the **view** return when the database does not enforce RLS?
2. Can that user **see the row** when the database does enforce RLS?

If the view says yes where the policy says no, that endpoint depends on RLS to be
safe. The test fails and names the endpoint, the user and the row.

It runs inside your existing test database and transactions. It does not parse
policies or view code, so it works with whatever your policies and views actually do.

## What it is not

- Not a policy linter. For static checks of the policies themselves, see
  [pgrls](https://github.com/pgrls/pgrls) and
  [Supabase splinter](https://github.com/supabase/splinter).
- Not a policy generator. See [django-rls](https://github.com/kdpisda/django-rls) and
  [django-boundary](https://github.com/icvoss/django-boundary).
- Not a black-box scanner. It needs your Django project and a PostgreSQL test database.

## Design

See [DESIGN.md](DESIGN.md) for the approach, scope and planned milestones.

## License

MIT
