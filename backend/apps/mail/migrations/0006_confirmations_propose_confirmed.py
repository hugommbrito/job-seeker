"""A confirmation now proposes Confirmed, not Applied (ADR 0054).

Proposals made from a confirmation before that, and still waiting, are pointed at Confirmed too,
so a waiting one and a new one ask for the same thing. Only what the proposal asks for changes:
no card moves until the person approves (project rule 4).

Row-level security is forced on both tables, for their owner as well, so the update runs once per
person with that person's id set, the way ``tenant_context`` does it.
"""

from django.db import migrations

_REPOINT = """
DO $$
DECLARE
    person bigint;
BEGIN
    FOR person IN SELECT id FROM accounts_user LOOP
        PERFORM set_config('app.user_id', person::text, true);
        UPDATE mail_mailproposal AS proposal
           SET target_stage = '{to}'
          FROM mail_mailreading AS reading
         WHERE reading.message_id = proposal.message_id
           AND reading.kind = 'confirmation'
           AND proposal.status = 'pending'
           AND proposal.target_stage = '{from_}';
    END LOOP;
    PERFORM set_config('app.user_id', '', true);
END
$$;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("mail", "0005_mailsender"),
        ("applications", "0004_confirmed_stage"),
    ]

    operations = [
        migrations.RunSQL(
            sql=_REPOINT.format(from_="applied", to="confirmed"),
            reverse_sql=_REPOINT.format(from_="confirmed", to="applied"),
        ),
    ]
