"""Connecting a mailbox: the sealed password, the read-only reader, and who may hold the key."""

from __future__ import annotations

import ast
import json
import os
from datetime import date
from pathlib import Path

import pytest
from django.conf import settings
from nacl.public import PrivateKey

from apps.accounts.models import Role
from apps.mail import accounts, reader, sealing
from apps.mail.checks import key_problems, pair_problems
from apps.mail.models import AccountStatus, MailAccount
from apps.mail.providers import ALLOWED_HOSTS, IMAP_PORT, PROVIDERS
from apps.tenancy.context import tenant_context
from tests.fakes import FakeImapServer

PASSWORD = "app-password"
ADDRESS = "person@example.test"


@pytest.fixture
def mail_keys(monkeypatch, tmp_path):
    """A key pair: the public half in the settings, the private half as the worker's file."""
    private = PrivateKey.generate()
    key_file = tmp_path / "private_key"
    key_file.write_text(sealing.encode_key(bytes(private)) + "\n")
    monkeypatch.setenv("MAIL_SEAL_PRIVATE_KEY_FILE", str(key_file))
    monkeypatch.setattr(
        settings, "MAIL_SEAL_PUBLIC_KEY", sealing.encode_key(bytes(private.public_key))
    )
    return private


@pytest.fixture
def imap(monkeypatch):
    server = FakeImapServer(username=ADDRESS, password=PASSWORD)
    monkeypatch.setattr(reader, "IMAP_CLASS", server.connect)
    return server


def credential(**changes) -> sealing.Credential:
    values = {"host": "imap.gmail.com", "port": 993, "username": ADDRESS, "password": PASSWORD}
    return sealing.Credential(**{**values, **changes})


# --- Sealing


def test_a_sealed_login_opens_only_with_the_private_key(mail_keys):
    sealed = sealing.seal(credential(), sealing.public_key())
    assert PASSWORD.encode() not in sealed
    assert sealing.unseal(sealed, sealing.private_key()) == credential()
    with pytest.raises(sealing.SealingError, match="does_not_open"):
        sealing.unseal(sealed, PrivateKey.generate())


def test_a_credential_never_shows_its_password():
    assert PASSWORD not in repr(credential())
    assert PASSWORD not in str(credential())
    assert PASSWORD not in f"{[credential()]}"


def test_a_key_that_is_not_32_bytes_of_base64_is_refused(monkeypatch):
    monkeypatch.setattr(settings, "MAIL_SEAL_PUBLIC_KEY", "not a key")
    with pytest.raises(sealing.SealingError, match="not_base64"):
        sealing.public_key()
    monkeypatch.setattr(settings, "MAIL_SEAL_PUBLIC_KEY", sealing.encode_key(b"short"))
    with pytest.raises(sealing.SealingError, match="wrong_length"):
        sealing.public_key()


# --- Who may hold the key


def test_the_private_key_as_a_variable_is_refused_in_every_service():
    for service in ("api", "worker", "beat", "mail-reader"):
        errors = key_problems({"MAIL_SEAL_PRIVATE_KEY": "x"}, service)
        assert [error.id for error in errors] == ["mail.E001"], service


def test_the_private_key_file_is_refused_anywhere_but_the_mail_worker():
    environ = {"MAIL_SEAL_PRIVATE_KEY_FILE": "/run/secrets/mail/private_key"}
    for service in ("api", "worker", "beat", "migrate"):
        assert [error.id for error in key_problems(environ, service)] == ["mail.E002"], service
    assert key_problems(environ, "mail-reader") == []
    assert key_problems({}, "api") == []


def test_the_mail_worker_refuses_a_public_key_that_is_not_its_own(mail_keys, monkeypatch):
    assert pair_problems() == []
    other = PrivateKey.generate().public_key
    monkeypatch.setattr(settings, "MAIL_SEAL_PUBLIC_KEY", sealing.encode_key(bytes(other)))
    assert [error.id for error in pair_problems()] == ["mail.E004"]
    Path(os.environ["MAIL_SEAL_PRIVATE_KEY_FILE"]).write_text("garbage")
    assert [error.id for error in pair_problems()] == ["mail.E003"]


# --- The reader


def message(sender: str, subject: str = "Your application", body: str = "Thank you.") -> bytes:
    return (
        f"From: {sender}\r\nTo: {ADDRESS}\r\nSubject: {subject}\r\n"
        f"Message-ID: <{abs(hash((sender, subject, body)))}@example.test>\r\n"
        f"Date: Mon, 30 Nov 2026 10:00:00 +0000\r\n\r\n{body}\r\n"
    ).encode()


def test_only_the_listed_hosts_on_port_993_are_connected_to(imap):
    assert {"imap.gmail.com", "imap.zoho.com", "imappro.zoho.com"} == ALLOWED_HOSTS
    for wrong in (credential(host="imap.example.org"), credential(port=143)):
        with pytest.raises(reader.MailError, match="host_refused"):
            reader.connect(wrong)
    assert imap.hosts == []
    with reader.connect(credential()):
        pass
    assert imap.hosts == [("imap.gmail.com", IMAP_PORT)]


@pytest.mark.parametrize(("failure", "code"), [("tls", "tls"), ("unreachable", "unreachable")])
def test_a_connection_failure_is_a_code(imap, failure, code):
    imap.fail_connect = failure
    with pytest.raises(reader.MailError, match=code):
        reader.connect(credential())


def test_a_refused_password_is_a_code_and_keeps_no_server_text(imap):
    with pytest.raises(reader.MailError) as raised:
        reader.connect(credential(password="wrong"))
    assert raised.value.code == "auth_failed"
    assert str(raised.value) == "auth_failed"


def test_a_folder_is_opened_read_only(imap):
    imap.folders['Jobs/2026 "search"'] = imap.folders["INBOX"]
    with reader.connect(credential()) as mailbox:
        assert mailbox.open("INBOX").uidvalidity == 1
        mailbox.open('Jobs/2026 "search"')
        with pytest.raises(reader.MailError, match="folder_missing"):
            mailbox.open("Nowhere")
    assert imap.selected_readonly == [True, True, True]
    assert ("EXAMINE", '"Jobs/2026 \\"search\\""') in imap.commands


def test_search_asks_for_the_senders_since_a_day_and_fetching_marks_nothing_seen(imap):
    wanted = imap.add(message("Hiring <no-reply@ashbyhq.com>"), date(2026, 11, 30))
    imap.add(message("A friend <friend@example.org>"), date(2026, 11, 30))
    imap.add(message("Old <no-reply@ashbyhq.com>"), date(2026, 8, 1))
    senders = ["ashbyhq.com", *[f"sender{n}.example" for n in range(20)]]
    with reader.connect(credential()) as mailbox:
        mailbox.open("INBOX")
        assert mailbox.search(since=date(2026, 9, 1), senders=senders) == [wanted]
        envelope = mailbox.envelopes([wanted], ["FROM", "SUBJECT"])[0]
        raw = mailbox.message(wanted)
    assert envelope.uid == wanted
    assert envelope.size == len(raw)
    assert b"ashbyhq.com" in envelope.headers
    assert b"Thank you" not in envelope.headers
    assert raw == imap.folders["INBOX"].messages[0].raw
    # Two searches: fifteen senders to a line.
    searches = [command for command in imap.commands if command[0] == "SEARCH"]
    assert len(searches) == 2
    assert searches[0][:4] == ("SEARCH", "SINCE", "01-Sep-2026", "OR")
    assert imap.seen == set()


def test_a_fetch_answer_with_the_uid_after_the_body_is_read(imap):
    imap.uid_after_literal = True
    uid = imap.add(message("Hiring <no-reply@ashbyhq.com>"), date(2026, 11, 30))
    with reader.connect(credential()) as mailbox:
        mailbox.open("INBOX")
        assert mailbox.envelopes([uid], ["FROM"])[0].uid == uid
        assert b"Thank you." in mailbox.message(uid)


def test_a_sender_to_search_for_must_be_plain():
    assert reader.sender_criteria(["a.example", "b.example", "c.example"]) == [
        "OR", "FROM", '"a.example"', "OR", "FROM", '"b.example"', "FROM", '"c.example"',
    ]  # fmt: skip
    for wrong in ['a" OR ALL "', "a b", ""]:
        with pytest.raises(ValueError, match="plain"):
            reader.sender_criteria([wrong])


def test_the_reader_has_no_code_that_changes_a_mailbox():
    # Read the source: the only server calls are the read-only ones, every FETCH peeks, and no
    # command that stores flags, copies, moves, appends or expunges appears at all.
    source = (Path(reader.__file__)).read_text()
    tree = ast.parse(source)
    called = {
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Attribute)
        and node.func.value.attr == "_imap"
    }
    assert called == {"select", "response", "uid", "logout"}
    commands = {
        node.args[0].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "_command"
        and node.args
        and isinstance(node.args[0], ast.Constant)
    }
    assert commands == {"SEARCH", "FETCH"}
    for word in ("STORE", "COPY", "MOVE", "APPEND", "EXPUNGE", "Seen", "readonly=False"):
        assert word not in source, word
    fetched = [line for line in source.splitlines() if "BODY" in line and '"(' in line]
    assert fetched
    assert all("BODY.PEEK[" in line for line in fetched)


# --- Connecting through the api


@pytest.fixture
def member(make_user, client_for):
    user = make_user()
    return user, client_for(user)


def connect(client, **changes):
    payload = {"provider": "gmail", "address": ADDRESS, "password": PASSWORD, **changes}
    return client.post("/api/mail/accounts", payload, content_type="application/json")


def test_without_a_key_a_mailbox_cannot_be_connected(member, monkeypatch):
    monkeypatch.setattr(settings, "MAIL_SEAL_PUBLIC_KEY", "")
    _, client = member
    assert client.get("/api/mail/setup").json()["available"] is False
    response = connect(client)
    assert response.status_code == 503
    assert MailAccount.objects.count() == 0


def test_connecting_stores_the_login_sealed_and_the_mail_worker_tries_it(
    member, mail_keys, imap, django_capture_on_commit_callbacks
):
    user, client = member
    setup = client.get("/api/mail/setup").json()
    assert setup["available"] is True
    assert [p["key"] for p in setup["providers"]] == list(PROVIDERS)
    with django_capture_on_commit_callbacks(execute=True):
        response = connect(client, address="Person@Example.test ")
    assert response.status_code == 201, response.content
    assert PASSWORD not in response.content.decode()
    body = response.json()
    assert body["address"] == ADDRESS
    assert body["folders"] == ["INBOX"]
    with tenant_context(user.pk):
        account = MailAccount.objects.get()
        sealed = bytes(account.sealed_credential)
        assert account.status == AccountStatus.CONNECTED
        assert account.connected_at is not None
    assert PASSWORD.encode() not in sealed
    assert sealing.unseal(sealed, mail_keys).host == "imap.gmail.com"
    # Logged in and looked at the inbox, read-only, and nothing more.
    assert [command[0] for command in imap.commands] == ["LOGIN", "EXAMINE", "LOGOUT"]
    assert client.get("/api/mail/accounts").json()[0]["status"] == "connected"


def test_a_refused_password_is_shown_in_words_and_a_new_one_is_tried(
    member, mail_keys, imap, django_capture_on_commit_callbacks
):
    _, client = member
    with django_capture_on_commit_callbacks(execute=True):
        account_id = connect(client, password="wrong").json()["id"]
    listed = client.get("/api/mail/accounts").json()[0]
    assert listed["status"] == "failed"
    assert listed["last_error"] == "auth_failed"
    assert "app password" in listed["error_text"]
    with django_capture_on_commit_callbacks(execute=True):
        changed = client.patch(
            f"/api/mail/accounts/{account_id}",
            {"password": PASSWORD},
            content_type="application/json",
        )
    assert changed.status_code == 200
    assert client.get("/api/mail/accounts").json()[0]["status"] == "connected"


def test_a_mailbox_is_connected_once_and_can_be_disconnected(member, mail_keys, imap):
    _, client = member
    account_id = connect(client).json()["id"]
    assert connect(client).status_code == 409
    assert client.delete(f"/api/mail/accounts/{account_id}").status_code == 204
    assert client.get("/api/mail/accounts").json() == []


@pytest.mark.parametrize(
    "changes",
    [
        {"provider": "imap.example.org"},
        {"address": "not an address"},
        {"password": ""},
        {"folders": []},
        {"folders": ["Caixa de saída"]},
        {"folders": ["A", "B", "C", "D", "E", "F"]},
    ],
)
def test_what_cannot_be_connected_is_refused(member, mail_keys, changes):
    _, client = member
    response = connect(client, **changes)
    assert response.status_code == 422
    assert PASSWORD not in json.dumps(response.json())
    assert MailAccount.objects.count() == 0


def test_the_worker_without_its_key_says_so(member, mail_keys, imap, monkeypatch):
    user, client = member
    account_id = connect(client).json()["id"]
    monkeypatch.delenv("MAIL_SEAL_PRIVATE_KEY_FILE")
    assert accounts.check(user.pk, account_id) == "not_set_up"
    with tenant_context(user.pk):
        account = MailAccount.objects.get()
        assert account.status == AccountStatus.FAILED
        assert account.next_poll_at is not None
    assert imap.hosts == []


def test_the_guest_can_look_and_not_connect(make_user, client_for, mail_keys):
    guest = client_for(make_user(role=Role.DEMO))
    assert guest.get("/api/mail/accounts").status_code == 200
    assert connect(guest).status_code == 403
