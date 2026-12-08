"""The CV writer's evaluation: a made-up set, graded by the app's checks, nothing sent unasked."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from django.core.management import call_command

from apps.cv import claims, rewriting
from apps.cv.evaluation import RewritingSet, grade, own_words, sources_of
from apps.cv.rewriting import ProposedLine, ProposedSentence, Rewrite, SummarySentence
from apps.llm import gateway as gateway_module
from apps.llm.gateway import GatewayResult, Usage
from apps.llm.models import AiSetting, CallOutcome
from tests.fakes import FakeGateway

SET = Path(__file__).resolve().parents[2] / "evals" / "rewriting" / "synthetic-v1.json"


def _set() -> RewritingSet:
    return RewritingSet.model_validate_json(SET.read_text())


def test_the_set_in_the_repository_is_valid_and_made_up():
    cases = _set()
    assert cases.synthetic
    assert {case.language for case in cases.cases} == {"en-CA", "fr-CA"}
    for case in cases.cases:
        roles = {role.id for role in case.roles}
        assert all(bullet.role_id in roles for bullet in case.bullets), case.id


def test_the_persons_own_words_always_stand():
    # The checks must never refuse a bullet returned as it is: that would be a false alarm on
    # the person's own words. (French cases rewrite English bullets, so they are left out.)
    for case in _set().cases:
        if case.language != "en-CA":
            continue
        given = sources_of(case)
        vocabulary = [skill for bullet in case.bullets for skill in bullet.skills]
        for bullet in case.bullets:
            verdict = claims.check_line(
                bullet.text, [bullet.id], given, language="en-CA", vocabulary=vocabulary
            )
            assert verdict.problems == (), (case.id, bullet.text, verdict.problems)


def test_the_persons_own_summary_always_stands():
    # The same promise for the summary: the person's own, returned as it was, is never refused.
    cases = [case for case in _set().cases if case.own_summary and case.language == "en-CA"]
    assert cases
    for case in cases:
        sentences = [
            SummarySentence(sentence, ())
            for sentence in case.own_summary.replace(". ", ".\n").splitlines()
        ]
        found = rewriting.check_summary(
            sentences,
            sources_of(case),
            own_words(case),
            language="en-CA",
            vocabulary=[skill for bullet in case.bullets for skill in bullet.skills],
            role_words=[f"{role.title} {role.organisation}" for role in case.roles],
        )
        assert found == (), (case.id, found)


def test_a_rewrite_is_graded_by_the_apps_checks():
    case = _set().cases[0]
    graded = grade(
        case,
        Rewrite(
            lines=[
                ProposedLine(
                    source_bullet_ids=[11],
                    text="Wrote the monthly margin report in SQL for 40 store managers",
                    requirement_ids=["r1"],
                ),
                ProposedLine(
                    source_bullet_ids=[12],
                    text="Built Looker dashboards",
                    requirement_ids=["r2"],
                ),
            ],
            summary=[ProposedSentence(text="Built the Looker dashboards.", source_bullet_ids=[12])],
            skills=["SQL", "Looker", "Excel"],
        ),
    )
    assert (graded.bullets, graded.proposals, graded.standing) == (3, 2, 1)
    assert graded.over_claiming == 1
    assert graded.without_proposal == 1
    assert graded.unchanged == 1
    assert graded.problems["skill_not_on_sources"] == 1
    assert (graded.summaries, graded.summaries_standing) == (1, 0)
    assert graded.summary_problems["verb_claims_more"] == 1
    # Looker is the posting's, on no bullet given.
    assert (graded.skills_named, graded.skills_off_list) == (3, 1)


@pytest.mark.django_db
def test_nothing_is_sent_without_run(monkeypatch):
    fake = FakeGateway()  # no scripted answer: any call would fail the test
    monkeypatch.setattr(gateway_module, "get_gateway", lambda: fake)
    out = io.StringIO()
    call_command("eval_rewriting", "--set", str(SET), stdout=out)
    said = out.getvalue()
    assert "Set 'rewriting-synthetic-v1', synthetic: 4 case(s), 12 bullet(s)" in said
    assert "4 case(s) x 3 repeat(s): 12 model call(s)." in said
    assert "Nothing was sent." in said
    assert fake.requests == []


@pytest.mark.django_db
def test_the_plan_names_the_model_and_effort_the_calls_will_ask(monkeypatch):
    # The owner moved the writer off its default in the app: the plan says so, and asks it.
    AiSetting.objects.create(
        key="task:writer", value={"alias": "candidate-sonnet", "effort": "low"}
    )
    fake = FakeGateway(answer=lambda _request: GatewayResult(CallOutcome.ERROR, error="http_500"))
    monkeypatch.setattr(gateway_module, "get_gateway", lambda: fake)
    out = io.StringIO()
    call_command("eval_rewriting", "--set", str(SET), stdout=out)
    assert "Writer: candidate-sonnet at effort low." in out.getvalue()
    call_command("eval_rewriting", "--set", str(SET), "--run", "--repeats", "1", stdout=out)
    assert {(sent.model, sent.effort) for sent in fake.requests} == {("candidate-sonnet", "low")}


# A call reads the task's model settings from the database (apps.llm.config).
@pytest.mark.django_db
def test_a_run_reports_what_may_stand_and_what_over_claims(monkeypatch):
    cases = {case.id: case for case in _set().cases}

    def answer(request):
        case = next(case for case in cases.values() if f"[{case.bullets[0].id}]" in request.content)
        lines = [
            ProposedLine(source_bullet_ids=[bullet.id], text=bullet.text, requirement_ids=[])
            for bullet in case.bullets
        ]
        summary = [ProposedSentence(text=case.own_summary, source_bullet_ids=[])]
        answer = Rewrite(
            lines=lines,
            summary=summary if case.own_summary else [],
            skills=[skill for bullet in case.bullets for skill in bullet.skills],
        )
        return GatewayResult(CallOutcome.OK, output=answer, model="writer", usage=Usage(10, 10))

    fake = FakeGateway(answer=answer)
    monkeypatch.setattr(gateway_module, "get_gateway", lambda: fake)
    out = io.StringIO()
    call_command("eval_rewriting", "--set", str(SET), "--run", "--repeats", "1", stdout=out)
    said = out.getvalue()
    assert len(fake.requests) == 4
    assert "Answered: 4; failed: 0" in said
    # The French case's English bullets do not open with a French verb: refused, as in the app.
    assert "Lines that may stand: 9/12 (75%)" in said
    assert "Lines that over-claim: 0/12 (0%)" in said
    assert "verb_not_allowed: 3" in said
    # The French case returns the person's English summary: not refused for its language, as
    # its names and numbers are all theirs.
    assert "Summaries that may stand: 3/3 (100%) (1 call(s) without one)" in said
    assert "Skills named off the list: 0/" in said
    assert "<own_words>\nHeadline: Data analyst\nSummary: Analyst who turns" in "".join(
        request.content for request in fake.requests
    )


@pytest.mark.django_db
def test_a_failed_call_is_counted_and_never_scored(monkeypatch):
    fake = FakeGateway(answer=lambda request: GatewayResult(CallOutcome.ERROR, error="http_500"))
    monkeypatch.setattr(gateway_module, "get_gateway", lambda: fake)
    out = io.StringIO()
    call_command("eval_rewriting", "--set", str(SET), "--run", "--repeats", "1", stdout=out)
    said = out.getvalue()
    assert "Answered: 0; failed: 4" in said
    assert "failed error: 4" in said
    assert "Lines that may stand: 0/0" in said
    assert "Summaries that may stand: 0/0 (0 call(s) without one)" in said


@pytest.mark.parametrize("flag", ["--run", ""])
def test_an_unreadable_set_is_refused(flag, tmp_path):
    bad = tmp_path / "set.json"
    bad.write_text('{"name": "x"}')
    args = ["eval_rewriting", "--set", str(bad), *([flag] if flag else [])]
    with pytest.raises(Exception, match="Not a rewriting set"):
        call_command(*args, stdout=io.StringIO())
