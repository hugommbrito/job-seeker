"""Migrations against a database that is in use.

Production holds real data, and during a deploy the migrations are applied while the previous
version of the app is still running. Two things follow, and both are checked here from the
migration files themselves, so that the next migration cannot forget them.
"""

from __future__ import annotations

from django.db import migrations
from django.db.migrations.loader import MigrationLoader
from django.db.models.fields import NOT_PROVIDED

# Columns added before the instance held real data, when there was no previous version to
# keep working. Deployed as they are; listed so that the rule below has no silent exceptions.
BEFORE_REAL_USE = {
    ("applications", "0003_application_user_posting"),
    ("postings", "0003_jobposting_description_is_snippet"),
    ("profiles", "0002_profile_hard_profile_home_label_and_more"),
}


def _our_migrations():
    # From the files alone: what matters is what a migration will do, not what has been applied.
    loader = MigrationLoader(None)
    for (app, name), migration in sorted(loader.disk_migrations.items()):
        if migration.__module__.startswith("apps."):
            yield app, name, migration


def test_a_column_added_to_a_table_can_be_left_out_by_the_version_still_running():
    # The previous version does not know the new column and inserts rows without it. A column
    # that is NOT NULL and has no default of the database's own makes each such insert fail,
    # for as long as the deploy takes. Django's `default=` is not enough: it is applied by the
    # new code, and removed from the table as soon as the column has been added.
    unsafe = []
    for app, name, migration in _our_migrations():
        if (app, name) in BEFORE_REAL_USE:
            continue
        # A table made by this same migration has no rows and no older version writing to it.
        new_here = {
            operation.name.lower()
            for operation in migration.operations
            if isinstance(operation, migrations.CreateModel)
        }
        for operation in migration.operations:
            if not isinstance(operation, migrations.AddField):
                continue
            if operation.model_name.lower() in new_here:
                continue
            field = operation.field
            if not field.null and field.db_default is NOT_PROVIDED and not field.many_to_many:
                unsafe.append(f"{app}.{name}: {operation.model_name}.{operation.name}")
    assert not unsafe, (
        "Give each of these `db_default=` or `null=True`, so that the version still running "
        f"during the deploy can insert without it: {unsafe}"
    )


def test_no_migration_drops_or_renames_what_the_running_version_reads():
    # Removing or renaming a column or a table breaks the previous version at once. It is done
    # in two deploys (stop using it, then remove it), and the second one is added to this list
    # by hand, on purpose.
    destructive = (
        migrations.RemoveField,
        migrations.DeleteModel,
        migrations.RenameField,
        migrations.RenameModel,
    )
    found = [
        f"{app}.{name}: {type(operation).__name__}"
        for app, name, migration in _our_migrations()
        for operation in migration.operations
        if isinstance(operation, destructive)
    ]
    assert not found, f"Not safe while the previous version runs: {found}"
