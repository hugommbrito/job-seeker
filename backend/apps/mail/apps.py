from django.apps import AppConfig


class MailConfig(AppConfig):
    name = "apps.mail"

    def ready(self) -> None:
        # Registers the checks that keep the sealing key out of every service but one.
        from apps.mail import checks  # noqa: F401
