"""What a call sent, built again from its source and proven by its hash to be what was sent."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from apps.experience import bank
from apps.llm.models import LlmCall
from apps.llm.rebuild import BUILDERS, NOT_REBUILDABLE, rebuild
from apps.postings.models import JobPosting
from apps.tenancy.context import tenant_context
from tests import test_mail_reading as mail_tests
from tests.mail_fixtures import SYNTHETIC
from tests.ranking_fixtures import make_posting, rank_and_judge

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("no_waiting")]

APPS = Path(__file__).resolve().parents[1] / "apps"


def calls_of(user, task):
    with tenant_context(user.pk):
        return list(LlmCall.objects.filter(task=task).order_by("id"))


def rebuilt(user, call):
    with tenant_context(user.pk):
        return rebuild(call)


def test_every_kind_of_call_the_app_makes_can_be_shown_again_or_says_why_not():
    # Each entity a model call names, read from the call sites themselves.
    named = set()
    for path in APPS.rglob("*.py"):
        named |= set(re.findall(r'entity=\("([a-z_]+)"', path.read_text()))
    shown = {entity for _task, entity in BUILDERS}
    assert named - shown == {"watch"}, "a new kind of call needs a builder in apps.llm.rebuild"
    assert set(NOT_REBUILDABLE) == {"company-tagger", "embedder"}


def test_a_posting_read_and_judged_is_shown_exactly_as_it_was_sent(person, company, gateway):
    make_posting(company)
    rank_and_judge(person)
    (reading,) = calls_of(person, "extractor")
    (verdict,) = calls_of(person, "fit-judge")

    sent = rebuilt(person, reading)
    assert (sent.status, sent.output) == ("identical", "Extracted")
    # The very text the model was given, and the very instructions.
    (request_one, request_two) = gateway.requests
    assert (sent.system, sent.content) == (request_one.system, request_one.content)
    judged = rebuilt(person, verdict)
    assert judged.status == "identical"
    assert (judged.system, judged.content) == (request_two.system, request_two.content)
    assert "Wrote the monthly margin report in SQL" in judged.system

    # The experience changed since: what is shown is what would be sent today, and it says so.
    with tenant_context(person.pk):
        role = bank.create_role(bank.RoleFields(title="Lead", organisation="Example Retail Ltd"))
        bank.add_bullet(role, bank.BulletFields(text="Ran the data team", evidence_level="led"))
    later = rebuilt(person, verdict)
    assert later.status == "changed"
    assert "would be sent today" in later.note
    JobPosting.objects.filter(pk=reading.entity_id).update(description_text="Rewritten.")
    assert rebuilt(person, reading).status == "changed"


def test_an_email_read_is_shown_exactly_as_it_was_sent(mailbox, imap, mail_model):
    user, _ = mailbox
    [message_id] = mail_tests.fetch(mailbox, imap, SYNTHETIC[1])
    mail_tests.reading.read(user.pk, message_id)
    (call,) = calls_of(user, "email-classifier")
    sent = rebuilt(user, call)
    [request] = mail_model.requests
    assert (sent.status, sent.content, sent.system) == (
        "identical",
        request.content,
        request.system,
    )


def test_a_call_whose_source_is_gone_or_that_is_no_one_prompt_says_so(make_user):
    user = make_user()
    with tenant_context(user.pk):
        gone = LlmCall.objects.create(
            task="extractor", entity_type="job_posting", entity_id=999_999,
            prompt_version="x", input_hash="h", outcome="ok",
        )  # fmt: skip
        batch = LlmCall.objects.create(
            task="company-tagger", entity_type="watch", entity_id=1,
            prompt_version="tags-v1", input_hash="h", outcome="ok", response={"companies": []},
        )  # fmt: skip
    assert rebuilt(user, gone).status == "gone"
    tagging = rebuilt(user, batch)
    assert (tagging.status, tagging.content) == ("not_rebuildable", "")
    assert "twenty companies" in tagging.note


def test_the_call_detail_carries_what_was_sent(person, company, gateway, client_for):
    make_posting(company)
    rank_and_judge(person)
    (verdict,) = calls_of(person, "fit-judge")
    detail = client_for(person).get(f"/api/ai/calls/{verdict.pk}").json()
    assert detail["prompt"]["status"] == "identical"
    assert detail["prompt"]["output"] == "FitVerdict"
    assert detail["prompt"]["content"].startswith("Title: Data Analyst")
