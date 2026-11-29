"""`manage.py vapid_key`: make the key pair web push needs, and print it.

    manage.py vapid_key

Nothing is stored and nothing is sent. The two lines it prints are the two variables to set:
the public key for every service, the private key for the worker alone. Changing the pair
later means every browser has to turn notifications on again: a subscription is tied to the
key it was made with.
"""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand

from apps.notifications.webpush import new_key_pair


class Command(BaseCommand):
    help = "Print a new VAPID key pair for web push. Stores nothing."

    def handle(self, *args: Any, **options: Any) -> None:
        private, public = new_key_pair()
        self.stdout.write(f"VAPID_PUBLIC_KEY={public}")
        self.stdout.write(f"VAPID_PRIVATE_KEY={private}")
