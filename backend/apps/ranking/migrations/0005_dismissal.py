"""A posting a person sets aside, and why (ADR 0066). The thumbs it replaces stay in the table.

Two new columns: a nullable time and a reason with a database default, so adding them does not
rewrite the table and every row reads as "not set aside" at once.

A thumb down said "I do not want this one", which is what setting a posting aside now says: each
becomes a posting set aside with no reason given, ruled out at once with the reason "dismissed"
the way the feed does it. Not one on the board, where the board decides, nor one a filter had
ruled out already: the thumb agreed with the filter. A thumb up has no successor; saving to the
board is the positive answer now. Row-level security is forced on `ranking_postingscore`, for
its owner as well, so the update runs once per person with that person's id set, the way
``tenant_context`` does it.

The two thumb columns leave the model but not the database: the running release still reads
them until the new one replaces it, and their database default lets the new one insert rows
without them. A later migration drops them.
"""

from django.db import migrations, models

_THUMBS_DOWN_SET_ASIDE = """
DO $$
DECLARE
    person bigint;
BEGIN
    FOR person IN SELECT id FROM accounts_user LOOP
        PERFORM set_config('app.user_id', person::text, true);
        UPDATE ranking_postingscore
        SET dismissed_at = updated_at,
            eliminated = true,
            eliminations = '[{"reason": "dismissed"}]'::jsonb
        WHERE feedback = 'down' AND NOT eliminated AND application_id IS NULL
          AND dismissed_at IS NULL;
    END LOOP;
    PERFORM set_config('app.user_id', '', true);
END
$$;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("ranking", "0004_golden_label"),
        ("accounts", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="postingscore",
            name="dismissed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="postingscore",
            name="dismissed_reason",
            field=models.CharField(
                blank=True,
                choices=[
                    ("", "No reason given"),
                    ("wrong_role", "Not the kind of work I do"),
                    ("seniority", "Wrong level"),
                    ("place", "Location or workplace"),
                    ("pay", "Pay"),
                    ("company", "Not this company or team"),
                    ("other", "Something else"),
                ],
                db_default="",
                default="",
                max_length=16,
            ),
        ),
        migrations.AddConstraint(
            model_name="postingscore",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "dismissed_reason__in",
                        ["", "wrong_role", "seniority", "place", "pay", "company", "other"],
                    )
                ),
                name="posting_score_dismissed_reason_valid",
            ),
        ),
        # Before the thumbs leave the model: the update reads them.
        migrations.RunSQL(_THUMBS_DOWN_SET_ASIDE, migrations.RunSQL.noop),
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.RemoveConstraint(
                    model_name="postingscore", name="posting_score_feedback_valid"
                ),
                migrations.RemoveField(model_name="postingscore", name="feedback"),
                migrations.RemoveField(model_name="postingscore", name="feedback_note"),
            ],
            database_operations=[],
        ),
    ]
