from django.db import migrations

POLICIES = [
    (
        "notes_note_tenant_select",
        "FOR SELECT USING (current_setting('app.tenant_id', true) = tenant_id::text)",
    ),
    (
        "notes_note_tenant_insert",
        "FOR INSERT WITH CHECK (current_setting('app.tenant_id', true) = tenant_id::text)",
    ),
    (
        "notes_note_tenant_update",
        "FOR UPDATE USING (current_setting('app.tenant_id', true) = tenant_id::text) "
        "WITH CHECK (current_setting('app.tenant_id', true) = tenant_id::text)",
    ),
    (
        "notes_note_tenant_delete",
        "FOR DELETE USING (current_setting('app.tenant_id', true) = tenant_id::text)",
    ),
]


class Migration(migrations.Migration):
    dependencies = [
        ("notes", "0001_initial"),
    ]

    operations = [
        migrations.RunSQL(
            sql=[
                "ALTER TABLE notes_note ENABLE ROW LEVEL SECURITY",
                *[
                    f"CREATE POLICY {name} ON notes_note {clause}"
                    for name, clause in POLICIES
                ],
            ],
            reverse_sql=[
                *[f"DROP POLICY IF EXISTS {name} ON notes_note" for name, _ in POLICIES],
                "ALTER TABLE notes_note DISABLE ROW LEVEL SECURITY",
            ],
        ),
    ]
