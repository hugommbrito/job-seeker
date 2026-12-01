"""Reading a mailbox over IMAP, and nothing else.

Plan, Phase 4: the mailbox is selected read-only (EXAMINE) and bodies are fetched with
BODY.PEEK, so nothing the app does marks a message as seen. This module has no code that
stores flags, copies, moves, appends or expunges, and a test reads it to keep it that way.

``connect`` is the only way in. It refuses a host that is not on the provider list
(``apps.mail.providers``) and a port other than 993, verifies the server's certificate and
host name, and maps every failure to a short code (``apps.mail.models.ACCOUNT_ERRORS``). A
server's own error text can quote the login, so it is never kept.

The connection class is ``imaplib.IMAP4_SSL``; tests replace ``IMAP_CLASS`` with a stand-in
server, so the code below runs as it does in production.
"""

from __future__ import annotations

import contextlib
import imaplib
import re
import ssl
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, Protocol

from apps.mail.providers import ALLOWED_HOSTS, IMAP_PORT
from apps.mail.sealing import Credential

TIMEOUT_SECONDS = 30
# Senders per SEARCH: a long OR chain is one line, and some servers cap a line's length.
SENDERS_PER_SEARCH = 15
# Headers fetched per FETCH when looking at many messages at once.
ENVELOPES_PER_FETCH = 100

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
# A sender in a SEARCH is sent as a quoted string; this keeps it one.
_SEARCHABLE = re.compile(r"^[A-Za-z0-9.@_+-]{1,254}$")
_UID = re.compile(rb"\bUID (\d+)")
_SIZE = re.compile(rb"\bRFC822\.SIZE (\d+)")


class MailError(Exception):
    """Reading failed. ``code`` is a key of ``ACCOUNT_ERRORS``; there is no other detail."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class ImapConnection(Protocol):
    """The part of ``imaplib.IMAP4_SSL`` this module uses."""

    def login(self, user: str, password: str) -> tuple[str, list[Any]]: ...
    def select(self, mailbox: str = ..., readonly: bool = ...) -> tuple[str, list[Any]]: ...
    def response(self, code: str) -> tuple[str, list[Any]]: ...
    def uid(self, command: str, *args: str) -> tuple[str, list[Any]]: ...
    def logout(self) -> tuple[str, list[Any]]: ...


IMAP_CLASS: Any = imaplib.IMAP4_SSL


@dataclass(frozen=True)
class Folder:
    name: str
    uidvalidity: int


@dataclass(frozen=True)
class Envelope:
    """What FETCH gives without the body: the UID, the size, and some header lines."""

    uid: int
    size: int
    headers: bytes


def imap_date(day: date) -> str:
    # By hand: strftime's month names follow the locale, and IMAP's are always English.
    return f"{day.day:02d}-{_MONTHS[day.month - 1]}-{day.year}"


def quoted(text: str) -> str:
    """A folder name or a search term as an IMAP quoted string."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def sender_criteria(senders: Sequence[str]) -> list[str]:
    """``OR FROM a OR FROM b FROM c``: a message from any of them.

    IMAP matches FROM as a substring of the header, so "example.com" also finds
    "jobs.example.com" and, wrongly, "notexample.com"; the caller checks each sender's domain
    exactly after fetching the headers.
    """
    terms = []
    for sender in senders:
        if not _SEARCHABLE.match(sender):
            raise ValueError("a sender to search for must be a plain address or domain")
        terms.append(["FROM", quoted(sender)])
    if not terms:
        raise ValueError("no senders to search for")
    criteria: list[str] = []
    for term in terms[:-1]:
        criteria += ["OR", *term]
    return criteria + terms[-1]


def _items(data: list[Any]) -> Iterator[tuple[bytes, bytes]]:
    """(the FETCH line without its literal, the literal) for each message in a FETCH answer.

    imaplib gives a message with a literal as a tuple (text before it, the literal), and what
    follows the literal as the next plain item; servers differ on whether UID comes first or
    last, so both are joined before reading it.
    """
    pending: tuple[bytes, bytes] | None = None
    for item in data:
        if isinstance(item, tuple):
            if pending is not None:
                yield pending
            pending = (item[0], item[1])
        elif isinstance(item, bytes) and pending is not None:
            pending = (pending[0] + b" " + item, pending[1])
            yield pending
            pending = None
    if pending is not None:
        yield pending


class Mailbox:
    """A logged-in, read-only session. Use it in a ``with`` block."""

    def __init__(self, connection: ImapConnection) -> None:
        self._imap = connection
        self.folder: Folder | None = None

    def __enter__(self) -> Mailbox:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        with contextlib.suppress(imaplib.IMAP4.error, OSError):
            self._imap.logout()

    def open(self, name: str) -> Folder:
        """EXAMINE the folder: read-only, so no flag changes, ever."""
        try:
            status, _ = self._imap.select(quoted(name), readonly=True)
        except imaplib.IMAP4.error as error:
            raise MailError("folder_missing") from error
        if status != "OK":
            raise MailError("folder_missing")
        _, values = self._imap.response("UIDVALIDITY")
        try:
            uidvalidity = int(values[0]) if values and values[0] is not None else 0
        except (TypeError, ValueError) as error:
            raise MailError("protocol") from error
        self.folder = Folder(name, uidvalidity)
        return self.folder

    def _command(self, command: str, *args: str) -> list[Any]:
        if self.folder is None:
            raise MailError("protocol")
        try:
            status, data = self._imap.uid(command, *args)
        except imaplib.IMAP4.abort as error:
            raise MailError("unreachable") from error
        except imaplib.IMAP4.error as error:
            raise MailError("protocol") from error
        except OSError as error:
            raise MailError("unreachable") from error
        if status != "OK":
            raise MailError("protocol")
        return data

    def search(self, *, since: date, senders: Sequence[str]) -> list[int]:
        """UIDs of messages received on or after ``since`` from any of ``senders``."""
        found: set[int] = set()
        for start in range(0, len(senders), SENDERS_PER_SEARCH):
            chunk = senders[start : start + SENDERS_PER_SEARCH]
            data = self._command("SEARCH", "SINCE", imap_date(since), *sender_criteria(chunk))
            for line in data:
                if isinstance(line, bytes):
                    found.update(int(token) for token in line.split() if token.isdigit())
        return sorted(found)

    def search_since(self, since: date) -> list[int]:
        """UIDs of every message received on or after ``since``: for the opt-in header pass."""
        data = self._command("SEARCH", "SINCE", imap_date(since))
        found: set[int] = set()
        for line in data:
            if isinstance(line, bytes):
                found.update(int(token) for token in line.split() if token.isdigit())
        return sorted(found)

    def envelopes(self, uids: Sequence[int], fields: Sequence[str]) -> list[Envelope]:
        """The size and the named header lines of each message, without touching its flags."""
        wanted = " ".join(fields)
        result: list[Envelope] = []
        for start in range(0, len(uids), ENVELOPES_PER_FETCH):
            chunk = ",".join(str(uid) for uid in uids[start : start + ENVELOPES_PER_FETCH])
            data = self._command(
                "FETCH", chunk, f"(UID RFC822.SIZE BODY.PEEK[HEADER.FIELDS ({wanted})])"
            )
            for meta, literal in _items(data):
                uid, size = _UID.search(meta), _SIZE.search(meta)
                if uid is None:
                    raise MailError("protocol")
                result.append(Envelope(int(uid[1]), int(size[1]) if size else 0, literal))
        return result

    def message(self, uid: int) -> bytes:
        """The whole message, as the server has it. PEEK: it stays unread."""
        data = self._command("FETCH", str(uid), "(UID BODY.PEEK[])")
        for meta, literal in _items(data):
            found = _UID.search(meta)
            if found is not None and int(found[1]) == uid:
                return literal
        raise MailError("protocol")


def connect(credential: Credential) -> Mailbox:
    """Log in to the server the credential names, if it is one this app may connect to."""
    if credential.host not in ALLOWED_HOSTS or credential.port != IMAP_PORT:
        raise MailError("host_refused")
    context = ssl.create_default_context()
    try:
        connection = IMAP_CLASS(
            credential.host, credential.port, ssl_context=context, timeout=TIMEOUT_SECONDS
        )
    except ssl.SSLCertVerificationError as error:
        raise MailError("tls") from error
    except (OSError, imaplib.IMAP4.error) as error:
        raise MailError("unreachable") from error
    try:
        connection.login(credential.username, credential.password)
    except imaplib.IMAP4.abort as error:
        raise MailError("unreachable") from error
    except imaplib.IMAP4.error as error:
        raise MailError("auth_failed") from error
    except OSError as error:
        raise MailError("unreachable") from error
    return Mailbox(connection)
