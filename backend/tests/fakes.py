"""Stand-ins for the services the app reaches over the network. No test ever calls a real one."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

from apps.llm.embeddings import Embedded, EmbeddingFailed
from apps.llm.gateway import GatewayRequest, GatewayResult


@dataclass
class FakeGateway:
    """Answers each request with the next scripted result, or with ``answer(request)``."""

    results: list[GatewayResult] = field(default_factory=list)
    answer: Callable[[GatewayRequest], GatewayResult] | None = None
    requests: list[GatewayRequest] = field(default_factory=list)

    def run(self, request: GatewayRequest) -> GatewayResult:
        self.requests.append(request)
        if self.answer is not None:
            return self.answer(request)
        return self.results.pop(0)


@dataclass
class FakeBot:
    """A Telegram bot that records what it would send and serves a scripted inbox."""

    inbox: list = field(default_factory=list)
    sent: list[tuple[int, str]] = field(default_factory=list)
    fail_with: str | None = None

    def send(self, chat_id: int, text: str):
        from apps.notifications.telegram import SendResult

        if self.fail_with:
            return SendResult(False, self.fail_with)
        self.sent.append((chat_id, text))
        return SendResult(True)

    def updates(self, offset: int):
        return [update for update in self.inbox if update.update_id >= offset]


@dataclass
class FakeMailer:
    """A mail server that records what it would send."""

    sent: list[tuple[str, str, str]] = field(default_factory=list)
    fail_with: str | None = None

    def send(self, to: str, subject: str, body: str):
        from apps.notifications.telegram import SendResult

        if self.fail_with:
            return SendResult(False, self.fail_with)
        self.sent.append((to, subject, body))
        return SendResult(True)


@dataclass
class FakePusher:
    """A push service that records what it would send, and can say a browser is gone."""

    sent: list[tuple[str, dict]] = field(default_factory=list)
    gone: set[str] = field(default_factory=set)
    fail_with: str | None = None

    def send(self, subscription: dict, payload: bytes):
        import json

        from apps.notifications.telegram import SendResult

        if subscription["endpoint"] in self.gone:
            return SendResult(False, "gone")
        if self.fail_with:
            return SendResult(False, self.fail_with)
        self.sent.append((subscription["endpoint"], json.loads(payload)))
        return SendResult(True)


@dataclass
class FakeEmbedder:
    """Vectors made from the words of a text, so that similar texts really are close.

    Each of ``vocabulary`` is one axis; a text's vector counts how often each word occurs in
    it, padded with zeros to ``dimensions``. Deterministic, and meaningful enough to test an
    ordering with.
    """

    vocabulary: tuple[str, ...] = ("analyst", "engineer", "sql", "python", "manager", "nurse")
    dimensions: int = 1536
    fail_with: str | None = None
    batches: list[list[str]] = field(default_factory=list)

    def embed(self, texts: list[str]) -> Embedded:
        self.batches.append(list(texts))
        if self.fail_with:
            raise EmbeddingFailed(self.fail_with)
        vectors = []
        for text in texts:
            words = text.lower().split()
            counted = [
                float(sum(word.strip(".,") == term for word in words)) for term in self.vocabulary
            ]
            # Never the zero vector, which has no direction to compare.
            vectors.append([*counted, 0.01, *([0.0] * (self.dimensions - len(counted) - 1))])
        return Embedded(vectors=vectors, model="text-embedding-3-large", tokens=10 * len(texts))


@dataclass
class FakeMessage:
    uid: int
    raw: bytes
    # The day the server received it: what SEARCH SINCE compares.
    received: date


@dataclass
class FakeFolder:
    uidvalidity: int = 1
    messages: list[FakeMessage] = field(default_factory=list)


@dataclass
class FakeImapServer:
    """An IMAP server behind the same calls as ``imaplib.IMAP4_SSL``.

    Install it with ``monkeypatch.setattr(reader, "IMAP_CLASS", server.connect)``. It answers
    SEARCH (SINCE, FROM, OR) and FETCH as a server does, and records every command, the hosts
    it was asked for, and every message a command would have marked as seen.
    """

    username: str = "person@example.test"
    password: str = "app-password"
    folders: dict[str, FakeFolder] = field(default_factory=lambda: {"INBOX": FakeFolder()})
    # "tls", "unreachable": fail when connecting, the way imaplib does.
    fail_connect: str | None = None
    # Put UID after the literal in FETCH answers, as some servers do.
    uid_after_literal: bool = False
    commands: list[tuple] = field(default_factory=list)
    hosts: list[tuple[str, int]] = field(default_factory=list)
    seen: set[int] = field(default_factory=set)
    selected_readonly: list[bool] = field(default_factory=list)

    def add(self, raw: bytes, received: date, folder: str = "INBOX") -> int:
        box = self.folders.setdefault(folder, FakeFolder())
        uid = max((m.uid for m in box.messages), default=100) + 1
        box.messages.append(FakeMessage(uid, raw, received))
        return uid

    def connect(self, host: str, port: int, ssl_context=None, timeout=None):
        import socket
        import ssl

        self.hosts.append((host, port))
        if self.fail_connect == "tls":
            raise ssl.SSLCertVerificationError("certificate verify failed")
        if self.fail_connect == "unreachable":
            raise socket.gaierror("name or service not known")
        return _FakeImapConnection(self)


class _FakeImapConnection:
    def __init__(self, server: FakeImapServer) -> None:
        self.server = server
        self.folder: FakeFolder | None = None

    def _record(self, *command) -> None:
        self.server.commands.append(command)

    def login(self, user: str, password: str):
        import imaplib

        self._record("LOGIN")
        if (user, password) != (self.server.username, self.server.password):
            raise imaplib.IMAP4.error(b"[AUTHENTICATIONFAILED] Invalid credentials")
        return "OK", [b"Logged in"]

    def select(self, mailbox: str = "INBOX", readonly: bool = False):
        self._record("EXAMINE" if readonly else "SELECT", mailbox)
        self.server.selected_readonly.append(readonly)
        name = mailbox[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        self.folder = self.server.folders.get(name)
        if self.folder is None:
            return "NO", [b"Mailbox does not exist"]
        return "OK", [str(len(self.folder.messages)).encode()]

    def response(self, code: str):
        if code == "UIDVALIDITY" and self.folder is not None:
            return code, [str(self.folder.uidvalidity).encode()]
        return code, [None]

    def uid(self, command: str, *args: str):
        self._record(command, *args)
        assert self.folder is not None, "a UID command before SELECT"
        if command == "SEARCH":
            tokens = list(args)
            keys = []
            while tokens:
                keys.append(_search_key(tokens))
            found = [m.uid for m in self.folder.messages if all(key(m) for key in keys)]
            return "OK", [" ".join(str(uid) for uid in found).encode()]
        if command == "FETCH":
            wanted = {int(uid) for uid in args[0].split(",")}
            items = args[1]
            if "BODY[" in items.replace("BODY.PEEK[", "") or "RFC822)" in items:
                self.server.seen.update(wanted)
            data: list = []
            for index, message in enumerate(self.folder.messages, start=1):
                if message.uid not in wanted:
                    continue
                if "HEADER.FIELDS" in items:
                    fields = items.split("HEADER.FIELDS (", 1)[1].split(")", 1)[0].split()
                    literal = _header_lines(message.raw, fields)
                    section = f"BODY[HEADER.FIELDS ({' '.join(fields)})]"
                    head = f"{index} (UID {message.uid} RFC822.SIZE {len(message.raw)} {section}"
                else:
                    literal = message.raw
                    head = f"{index} (UID {message.uid} BODY[]"
                if self.server.uid_after_literal:
                    head = head.replace(f"UID {message.uid} ", "")
                    data.append((f"{head} {{{len(literal)}}}".encode(), literal))
                    data.append(f" UID {message.uid})".encode())
                else:
                    data += [(f"{head} {{{len(literal)}}}".encode(), literal), b")"]
            return "OK", data
        raise AssertionError(f"the reader sent {command}, which a read-only reader never does")

    def logout(self):
        self._record("LOGOUT")
        return "BYE", [b"Logging out"]


def _search_key(tokens: list[str]):
    from datetime import datetime
    from email.parser import BytesHeaderParser

    name = tokens.pop(0)
    if name == "OR":
        left, right = _search_key(tokens), _search_key(tokens)
        return lambda message: left(message) or right(message)
    if name == "SINCE":
        day = datetime.strptime(tokens.pop(0), "%d-%b-%Y").date()
        return lambda message: message.received >= day
    if name == "FROM":
        term = tokens.pop(0).strip('"').lower()

        def matches(message) -> bool:
            sender = BytesHeaderParser().parsebytes(message.raw)["From"] or ""
            return term in str(sender).lower()

        return matches
    raise AssertionError(f"search key {name} is not understood by the fake")


def _header_lines(raw: bytes, fields: list[str]) -> bytes:
    from email.parser import BytesHeaderParser

    headers = BytesHeaderParser().parsebytes(raw)
    lines = [f"{name}: {value}" for name in fields for value in headers.get_all(name) or []]
    return ("\r\n".join(lines) + "\r\n\r\n").encode()
