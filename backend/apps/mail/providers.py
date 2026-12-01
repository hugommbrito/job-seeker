"""The mail servers the app may connect to, written here and nowhere else.

A person picks one of these; the host it names goes into the sealed credential, and the mail
reader refuses to connect to any host that is not on this list, whatever the credential says.
So a stolen database row, or a mistake in the api, cannot point the mail reader at a server of
someone else's choosing with a person's password in hand.

Each host is the one the provider's own help pages give for IMAP (ADR 0038). A provider's
other data centres are added here, with a test, when someone needs one.
"""

from __future__ import annotations

from dataclasses import dataclass

# Implicit TLS from the first byte. Plain 143 with STARTTLS is not offered: a downgrade there
# would send the password in the clear.
IMAP_PORT = 993


@dataclass(frozen=True)
class Provider:
    key: str
    label: str
    host: str
    # Where the person makes the app password, shown next to the form.
    help: str


PROVIDERS: dict[str, Provider] = {
    provider.key: provider
    for provider in (
        Provider(
            key="zoho_paid",
            label="Zoho Mail, paid organisation (your own domain)",
            host="imappro.zoho.com",
            help=(
                "Turn on IMAP access in Zoho Mail's settings, under Mail Accounts. With "
                "two-factor authentication on, make an application-specific password in your "
                "Zoho account's security settings and use it here."
            ),
        ),
        Provider(
            key="zoho",
            label="Zoho Mail, personal or free organisation",
            host="imap.zoho.com",
            help=(
                "Turn on IMAP access in Zoho Mail's settings, under Mail Accounts. With "
                "two-factor authentication on, make an application-specific password in your "
                "Zoho account's security settings and use it here."
            ),
        ),
        Provider(
            key="gmail",
            label="Gmail",
            host="imap.gmail.com",
            help=(
                "App passwords need 2-Step Verification on your Google Account. Make one at "
                "myaccount.google.com/apppasswords and use it here."
            ),
        ),
    )
}

ALLOWED_HOSTS = frozenset(provider.host for provider in PROVIDERS.values())
