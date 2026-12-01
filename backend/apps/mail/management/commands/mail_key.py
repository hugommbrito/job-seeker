"""`manage.py mail_key`: print the public half of the mail reader's sealing key.

    manage.py mail_key

Run it in the mail reader, the one service the private key is mounted into. It prints the line
to set as a variable of the app, and says whether the variable already set matches. The private
key itself is never printed: it is made on the server as a file (runbook, section 11.1).
"""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError

from apps.mail import sealing


class Command(BaseCommand):
    help = "Print MAIL_SEAL_PUBLIC_KEY for the private key mounted here. Prints no secret."

    def handle(self, *args: Any, **options: Any) -> None:
        try:
            private = sealing.private_key()
            current = sealing.public_key()
        except sealing.SealingError as error:
            raise CommandError(
                f"A sealing key is not a base64 key of 32 bytes ({error})."
            ) from error
        if private is None:
            raise CommandError(
                "No private key here: run this in the mail reader, where "
                "MAIL_SEAL_PRIVATE_KEY_FILE names the mounted key."
            )
        public = sealing.encode_key(bytes(private.public_key))
        self.stdout.write(f"MAIL_SEAL_PUBLIC_KEY={public}")
        if current is None:
            self.stdout.write("Not set yet: set this variable in the app and redeploy.")
        elif current == private.public_key:
            self.stdout.write("The variable already set matches.")
        else:
            self.stdout.write(
                "The variable set is a different key: set it to the line above and redeploy. "
                "Mailboxes connected with the old key must be given their password again."
            )
