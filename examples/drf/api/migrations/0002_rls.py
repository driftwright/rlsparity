from django.db import migrations

POLICIES = [
    (
        "api_note_tenant_select",
        "FOR SELECT USING (current_setting('app.tenant_id', true) = tenant_id::text)",
    ),
    (
        "api_note_tenant_insert",
        "FOR INSERT WITH CHECK (current_setting('app.tenant_id', true) = tenant_id::text)",
    ),
    (
        "api_note_tenant_update",
        (
            "FOR UPDATE USING (current_setting('app.tenant_id', true) = tenant_id::text) "
            "WITH CHECK (current_setting('app.tenant_id', true) = tenant_id::text)"
        ),
    ),
    (
        "api_note_tenant_delete",
        "FOR DELETE USING (current_setting('app.tenant_id', true) = tenant_id::text)",
    ),
]


class Migration(migrations.Migration):
    dependencies = [
        ("api", "0001_initial"),
    ]

    operations = [
        migrations.RunSQL(
            sql=[
                "ALTER TABLE api_note ENABLE ROW LEVEL SECURITY",
                *[f"CREATE POLICY {name} ON api_note {clause}" for name, clause in POLICIES],
            ],
            reverse_sql=[
                *[f"DROP POLICY IF EXISTS {name} ON api_note" for name, _ in POLICIES],
                "ALTER TABLE api_note DISABLE ROW LEVEL SECURITY",
            ],
        ),
    ]
