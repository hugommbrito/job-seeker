"""The phase's acceptance: a set of messages replayed in a clean account gives what it expects."""

from __future__ import annotations

import json
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import CommandError, call_command

from apps.accounts.models import User
from apps.llm import gateway as gateway_module
from apps.mail import replay
from apps.mail.models import MailKind

pytestmark = pytest.mark.django_db

SETS = Path(__file__).resolve().parents[2] / "evals" / "mail"
SYNTHETIC_SET = SETS / "synthetic-v1.json"


def run(*arguments: str) -> str:
    out = StringIO()
    call_command("mail_replay", *arguments, stdout=out)
    return out.getvalue()


def test_every_set_here_is_made_up_and_covers_every_kind():
    files = sorted(SETS.glob("*.json"))
    assert files
    for file in files:
        data = replay.load_set(file.read_text())
        assert data.synthetic, file.name
    data = replay.load_set(SYNTHETIC_SET.read_text())
    kinds = {message.answer["kind"] for message in data.messages if message.answer}
    assert kinds == set(MailKind.values)
    # The acceptance's pair: one sender, one subject, two applications.
    pair = [message for message in data.messages if message.key.startswith("same-subject")]
    assert len(pair) == 2
    assert pair[0].sender == pair[1].sender
    assert pair[0].subject == pair[1].subject
    assert pair[0].expect.application != pair[1].expect.application


def test_without_run_nothing_is_created_or_sent(monkeypatch):
    monkeypatch.setattr(gateway_module, "get_gateway", lambda: pytest.fail("no call"))
    users = User.objects.count()
    out = run("--set", str(SYNTHETIC_SET))
    assert "3 application(s), 10 message(s), 0 model call(s)." in out
    assert "Nothing was created or sent." in out
    assert User.objects.count() == users


def test_the_synthetic_set_gives_every_expected_proposal_and_leaves_nothing(monkeypatch):
    monkeypatch.setattr(gateway_module, "get_gateway", lambda: None)
    users = User.objects.count()
    out = run("--set", str(SYNTHETIC_SET), "--run")
    assert "10 of 10 as expected." in out
    assert "same-subject-analyst: ok | rejection -> analyst (matched)" in out
    assert "same-subject-senior: ok | rejection -> senior (matched)" in out
    assert "made-elsewhere: ok | rejection -> - (none)" in out
    assert "a-friend: ok | kept out" in out
    assert out.rstrip().endswith("OK")
    # The temporary account is gone, and with it everything it owned.
    assert User.objects.count() == users
    # No message's text is printed.
    assert "careful review" not in out


def test_a_wrong_expectation_is_a_failure_that_says_what_came_instead(tmp_path, monkeypatch):
    monkeypatch.setattr(gateway_module, "get_gateway", lambda: None)
    data = json.loads(SYNTHETIC_SET.read_text())
    for message in data["messages"]:
        if message["key"] == "same-subject-senior":
            message["expect"]["application"] = "analyst"
    wrong = tmp_path / "wrong.json"
    wrong.write_text(json.dumps(data))
    out = StringIO()
    with pytest.raises(CommandError, match="did not give what the set expects"):
        call_command("mail_replay", "--set", str(wrong), "--run", stdout=out)
    assert "same-subject-senior: MISMATCH | rejection -> senior (matched)" in out.getvalue()
    assert "linked to senior, expected analyst" in out.getvalue()


def test_asking_the_model_without_a_gateway_reads_nothing_and_says_so(monkeypatch):
    monkeypatch.setattr(gateway_module, "get_gateway", lambda: None)
    out = StringIO()
    with pytest.raises(CommandError):
        call_command("mail_replay", "--set", str(SYNTHETIC_SET), "--run", "--ask-model", stdout=out)
    assert "9 model call(s)." in out.getvalue()
    assert "not read (unavailable)" in out.getvalue()


def test_a_set_that_is_not_one_is_refused(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"name": "x", "applications": [], "messages": [{"key": "m"}]}))
    with pytest.raises(CommandError, match="Not a replay set"):
        run("--set", str(bad))
