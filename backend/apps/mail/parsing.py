"""What the app keeps of a message: who sent it, when, what it says, and whether it is genuine.

A message is untrusted data (project rule 6): its text is kept as text and rendered as text, and
nothing in it is followed. Its HTML is reduced to text here; links, images and attachments are
not fetched or opened.

Whether a message is genuine comes from the Authentication-Results header that the person's own
mail provider adds on arrival. Only the topmost one is read: a receiving server adds its own
above whatever the message carried, so any lower one may have been written by the sender.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import getaddresses, parsedate_to_datetime

from apps.sources.text import html_to_text, tidy

# Enough for any reply an employer writes; a newsletter-length message is cut, and says so.
MAX_TEXT = 50_000
_METHODS = ("dkim", "spf", "dmarc")
_RESULT = re.compile(r"\b(dkim|spf|dmarc)=([a-z]+)", re.IGNORECASE)


@dataclass(frozen=True)
class Authentication:
    # Who checked: the provider's server named first in the header, or "" without one.
    by: str = ""
    # pass, fail, none, neutral, softfail, temperror, permerror, policy; "" when not stated.
    results: dict[str, str] = field(default_factory=dict)

    def as_json(self) -> dict[str, object]:
        return {"by": self.by, **{method: self.results.get(method, "") for method in _METHODS}}


@dataclass(frozen=True)
class Parsed:
    # Message-ID, or a digest of the headers for the rare message without one.
    key: str
    from_address: str
    from_name: str
    subject: str
    sent_at: datetime | None
    text: str
    truncated: bool
    authentication: Authentication


def authentication(value: str | None) -> Authentication:
    """Read one Authentication-Results header (RFC 8601)."""
    if not value:
        return Authentication()
    by = value.split(";", 1)[0].strip().split()[0] if value.strip() else ""
    results: dict[str, str] = {}
    for method, result in _RESULT.findall(value):
        method, result = method.lower(), result.lower()
        # Several signatures: one that passes is enough for DKIM.
        if results.get(method) != "pass":
            results[method] = result
    return Authentication(by=by[:100], results=results)


def _sender(message: EmailMessage) -> tuple[str, str]:
    pairs = getaddresses([str(message.get("From", ""))])
    for name, address in pairs:
        if "@" in address:
            return address.strip().lower()[:254], name.strip()[:200]
    return "", ""


def _date(message: EmailMessage) -> datetime | None:
    value = message.get("Date")
    if not value:
        return None
    try:
        parsed = parsedate_to_datetime(str(value))
    except TypeError, ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _body(message: EmailMessage) -> str:
    """The plain-text part when there is one; the HTML part reduced to text otherwise."""
    for preference in (("plain",), ("html",)):
        part = message.get_body(preferencelist=preference)
        if part is None:
            continue
        try:
            content = part.get_content()
        except LookupError, UnicodeError, AssertionError:
            payload = part.get_payload(decode=True)
            content = payload.decode("utf-8", "replace") if isinstance(payload, bytes) else ""
        if not isinstance(content, str):
            continue
        return tidy(html_to_text(content) if preference == ("html",) else content)
    return ""


def parse(raw: bytes) -> Parsed:
    message = BytesParser(policy=policy.default).parsebytes(raw)
    assert isinstance(message, EmailMessage)
    address, name = _sender(message)
    subject = " ".join(str(message.get("Subject", "")).split())[:500]
    message_id = str(message.get("Message-ID", "")).strip()[:500]
    sent_at = _date(message)
    key = (
        message_id
        or "sha256:"
        + hashlib.sha256(f"{address}\n{subject}\n{message.get('Date', '')}".encode()).hexdigest()
    )
    text = _body(message)
    results = message.get_all("Authentication-Results") or []
    return Parsed(
        key=key,
        from_address=address,
        from_name=name,
        subject=subject,
        sent_at=sent_at,
        text=text[:MAX_TEXT],
        truncated=len(text) > MAX_TEXT,
        authentication=authentication(str(results[0]) if results else None),
    )


def parse_headers(raw: bytes) -> tuple[str, str]:
    """From the header lines FETCH gave: the sender's address and the Message-ID."""
    message = BytesParser(policy=policy.default).parsebytes(raw, headersonly=True)
    assert isinstance(message, EmailMessage)
    address, _ = _sender(message)
    return address, str(message.get("Message-ID", "")).strip()[:500]
