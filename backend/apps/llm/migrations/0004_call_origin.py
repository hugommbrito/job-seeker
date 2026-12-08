"""Record who started the work a call is for, and move the email allowance onto its task (ADR 0058).

A new column with a database default: adding it does not rewrite the table, and every existing
row reads as "automatic" at once. The calls a person asked for are then marked from the kind of
entity they were for, the one fact that tells them apart in a row made before this. Row-level
security is forced on `llm_llmcall`, for its owner as well, so that update runs once per person
with that person's id set, the way ``tenant_context`` does it. A trial of another model used the
entity of the call it tried, so an old trial keeps that call's origin.

The owner's email allowance (`limits.mail_reads`) becomes the email reader's automatic limit
(`task:email-classifier.automatic_per_day`); without the move, the `limits` row would no longer
fit its shape and the owner's daily limit would fall back to its default.
"""

from django.db import migrations, models

# The entities only a person's action makes a call for. The rest (job_posting, posting_score,
# mail_message, watch, embedding_batch) are the schedule's.
ASKED_ENTITIES = (
    "application",
    "posting_analysis",
    "cv_build",
    "cover_letter",
    "user_posting",
    "office_lookup",
    "experience_import",
)

_MARK = """
DO $$
DECLARE
    person bigint;
BEGIN
    FOR person IN SELECT id FROM accounts_user LOOP
        PERFORM set_config('app.user_id', person::text, true);
        UPDATE llm_llmcall SET origin = 'asked' WHERE entity_type IN ({entities});
    END LOOP;
    PERFORM set_config('app.user_id', '', true);
END
$$;
""".format(entities=", ".join(f"'{entity}'" for entity in ASKED_ENTITIES))


def _move_mail_reads(apps, schema_editor):
    setting = apps.get_model("llm", "AiSetting")
    limits = setting.objects.filter(key="limits").first()
    if limits is None or "mail_reads" not in limits.value:
        return
    value = dict(limits.value)
    reads = value.pop("mail_reads")
    limits.value = value
    limits.save(update_fields=["value"])
    task, _ = setting.objects.get_or_create(key="task:email-classifier", defaults={"value": {}})
    task.value = {**task.value, "automatic_per_day": reads}
    task.save(update_fields=["value"])


def _restore_mail_reads(apps, schema_editor):
    setting = apps.get_model("llm", "AiSetting")
    task = setting.objects.filter(key="task:email-classifier").first()
    if task is None:
        return
    value = dict(task.value)
    value.pop("asked_per_day", None)
    reads = value.pop("automatic_per_day", None)
    task.value = value
    task.save(update_fields=["value"])
    if reads is not None:
        limits, _ = setting.objects.get_or_create(key="limits", defaults={"value": {}})
        limits.value = {**limits.value, "mail_reads": reads}
        limits.save(update_fields=["value"])


class Migration(migrations.Migration):
    dependencies = [
        ("llm", "0003_call_effort"),
        ("accounts", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="llmcall",
            name="origin",
            field=models.CharField(
                choices=[("automatic", "On a schedule"), ("asked", "When you ask")],
                db_default="automatic",
                default="automatic",
                max_length=16,
            ),
        ),
        migrations.AddConstraint(
            model_name="llmcall",
            constraint=models.CheckConstraint(
                condition=models.Q(("origin__in", ["automatic", "asked"])),
                name="llm_call_origin_valid",
            ),
        ),
        migrations.RunSQL(sql=_MARK, reverse_sql=migrations.RunSQL.noop),
        migrations.RunPython(_move_mail_reads, _restore_mail_reads),
    ]
