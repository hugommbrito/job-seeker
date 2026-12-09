"""The owner's settings for model tasks, judging again with a new model, and the budget."""

from __future__ import annotations

from decimal import Decimal

import httpx2
import pytest

from apps.accounts.models import Role
from apps.llm import budget, config
from apps.llm.config import spec_for
from apps.llm.models import AiSettingChange, GatewayBudget, LlmCall
from apps.notifications.models import Notification
from apps.profiles.models import Profile
from apps.ranking import judging
from apps.ranking.models import PostingScore
from apps.tenancy.context import tenant_context
from tests import test_mail_reading as mail_tests
from tests.mail_fixtures import SYNTHETIC
from tests.ranking_fixtures import make_posting, rank_and_judge, score_of

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("no_waiting")]

JSON = "application/json"


@pytest.fixture
def owner(person):
    """The ranking fixtures' member, made the owner: the one who may change the settings."""
    person.role = Role.OWNER
    person.save(update_fields=["role"])
    return person


def patch_task(client, **body):
    return client.patch("/api/ai/settings/tasks", data=body, content_type=JSON)


def asked(gateway, task_output_name):
    return [
        request.model for request in gateway.requests if request.output.__name__ == task_output_name
    ]


def test_only_the_owner_changes_a_model_and_each_change_is_recorded(owner, make_user, client_for):
    client = client_for(owner)
    settings_now = client.get("/api/ai/settings").json()
    judge = next(task for task in settings_now["tasks"] if task["name"] == "fit-judge")
    assert (judge["alias"], judge["default_alias"], judge["evaluations"]) == (
        "fit-judge",
        "fit-judge",
        {},
    )
    # The limit the client warns about at a high effort is the one the call is sent with.
    assert judge["max_tokens"] == spec_for("fit-judge").max_tokens
    assert "embedder" not in [task["name"] for task in settings_now["tasks"]]
    assert {alias["alias"] for alias in settings_now["aliases"]} >= {"candidate-sonnet"}

    changed = patch_task(client, task="fit-judge", alias="candidate-sonnet", effort="low")
    assert changed.status_code == 200
    judge = next(task for task in changed.json()["tasks"] if task["name"] == "fit-judge")
    assert (judge["alias"], judge["effort"]) == ("candidate-sonnet", "low")
    log = list(AiSettingChange.objects.order_by("field").values_list("field", "before", "after"))
    assert log == [("alias", None, "candidate-sonnet"), ("effort", None, "low")]
    # Back to the default: an empty value.
    patch_task(client, task="fit-judge", effort="")
    assert AiSettingChange.objects.filter(field="effort", after__isnull=True).exists()

    for refused in (
        {"task": "fit-judge", "alias": "embedder"},
        {"task": "fit-judge", "alias": "anything-at-all"},
        {"task": "fit-judge", "effort": "enormous"},
    ):
        assert patch_task(client, **refused).status_code == 422
    assert patch_task(client, task="embedder", paused=True).status_code == 404
    member = client_for(make_user())
    assert member.get("/api/ai/settings").status_code == 403
    assert patch_task(member, task="fit-judge", paused=True).status_code == 403
    guest = client_for(make_user(role=Role.DEMO))
    assert guest.get("/api/ai/settings").status_code == 403


def test_the_next_call_asks_the_alias_chosen_and_a_paused_task_sends_nothing(
    owner, company, gateway, client_for
):
    client = client_for(owner)
    patch_task(client, task="fit-judge", paused=True)
    make_posting(company)
    rank_and_judge(owner)
    assert asked(gateway, "FitVerdict") == []
    score = score_of(owner, company.postings.get())
    assert score.not_evaluated == "paused"
    with tenant_context(owner.pk):
        assert LlmCall.objects.filter(task="fit-judge", outcome="paused").count() == 1

    patch_task(client, task="fit-judge", paused=False, alias="candidate-sonnet")
    rank_and_judge(owner)
    assert asked(gateway, "FitVerdict") == ["candidate-sonnet"]
    assert score_of(owner, company.postings.get()).stage == "judged"
    with tenant_context(owner.pk):
        assert LlmCall.objects.get(task="fit-judge", outcome="ok").alias == "candidate-sonnet"


def test_an_email_that_waited_while_paused_is_read_once_resumed(mailbox, imap, mail_model):
    from apps.mail.models import MailReading, ReadingStatus

    user, _ = mailbox
    [message_id] = mail_tests.fetch(mailbox, imap, SYNTHETIC[1])
    config.change("task:email-classifier", config.TaskSetting, {"paused": True})
    # More runs than a failed reading is retried for: a pause is not a failure.
    for _run in range(mail_tests.reading.RETRY_AFTER_ATTEMPTS + 2):
        mail_tests.reading.read_waiting(user.pk)
    with tenant_context(user.pk):
        waited = MailReading.objects.get(message_id=message_id)
    assert (waited.status, waited.not_evaluated) == (ReadingStatus.NOT_EVALUATED, "paused")
    assert mail_model.requests == []

    config.change("task:email-classifier", config.TaskSetting, {"paused": False})
    mail_tests.reading.read_waiting(user.pk)
    with tenant_context(user.pk):
        assert MailReading.objects.get(message_id=message_id).status == ReadingStatus.READ


def test_the_daily_limit_is_the_owners_to_set_and_empty_is_the_default(owner, client_for, settings):
    client = client_for(owner)
    body = client.put("/api/ai/settings/limits", data={"daily_calls": 3}, content_type=JSON).json()
    assert body["limits"]["daily_calls"] == 3
    assert client.get("/api/ai").json()["limits"]["daily_calls"] == 3
    body = client.put("/api/ai/settings/limits", data={}, content_type=JSON).json()
    assert body["limits"]["daily_calls"] == settings.LLM_DAILY_CALLS_PER_USER
    bad = client.put("/api/ai/settings/limits", data={"daily_calls": 0}, content_type=JSON)
    assert bad.status_code == 422


def _per_day(body, task):
    entry = next(entry for entry in body["tasks"] if entry["name"] == task)
    return {limit["origin"]: (limit["limit"], limit["default"]) for limit in entry["per_day"]}


def test_each_tasks_own_limits_are_set_apart_for_each_origin(owner, client_for):
    client = client_for(owner)
    body = client.get("/api/ai/settings").json()
    assert _per_day(body, "fit-judge") == {"automatic": (None, None), "asked": (None, None)}
    assert _per_day(body, "email-classifier") == {"automatic": (40, 40)}
    assert _per_day(body, "writer") == {"asked": (None, None)}

    body = client.put(
        "/api/ai/settings/limits",
        data={
            "daily_calls": 250,
            "tasks": [
                {"task": "fit-judge", "automatic_per_day": 100, "asked_per_day": 30},
                {"task": "email-classifier", "automatic_per_day": 0},
            ],
        },
        content_type=JSON,
    ).json()
    assert body["limits"]["daily_calls"] == 250
    assert _per_day(body, "fit-judge") == {"automatic": (100, None), "asked": (30, None)}
    assert _per_day(body, "email-classifier") == {"automatic": (0, 40)}
    fields = {(change["key"], change["field"]) for change in body["changes"]}
    assert ("task:fit-judge", "automatic_per_day") in fields
    # The task's model is not touched by its limits.
    assert config.spec_for("fit-judge").alias == "fit-judge"

    # Empty goes back to the default; a limit or a task left out keeps its own.
    body = client.put(
        "/api/ai/settings/limits",
        data={"tasks": [{"task": "fit-judge", "automatic_per_day": None}]},
        content_type=JSON,
    ).json()
    assert _per_day(body, "fit-judge") == {"automatic": (None, None), "asked": (30, None)}
    assert _per_day(body, "email-classifier") == {"automatic": (0, 40)}


def test_a_limit_for_calls_a_task_never_makes_is_refused_and_nothing_is_saved(owner, client_for):
    client = client_for(owner)
    refused = client.put(
        "/api/ai/settings/limits",
        data={"daily_calls": 9, "tasks": [{"task": "writer", "automatic_per_day": 5}]},
        content_type=JSON,
    )
    assert refused.status_code == 422
    out_of_range = client.put(
        "/api/ai/settings/limits",
        data={
            "daily_calls": 9,
            "tasks": [
                {"task": "fit-judge", "automatic_per_day": 5},
                {"task": "writer", "asked_per_day": -1},
            ],
        },
        content_type=JSON,
    )
    assert out_of_range.status_code == 422
    body = client.get("/api/ai/settings").json()
    assert body["limits"]["daily_calls"] != 9
    assert _per_day(body, "fit-judge")["automatic"] == (None, None)
    unknown = client.put(
        "/api/ai/settings/limits", data={"tasks": [{"task": "embedder"}]}, content_type=JSON
    )
    assert unknown.status_code == 404


def test_judging_again_asks_the_new_model_only_after_confirming_the_count(
    owner, company, gateway, client_for
):
    client = client_for(owner)
    with tenant_context(owner.pk):
        Profile.objects.create(soft={"judged_per_day": 5})
    make_posting(company)
    rank_and_judge(owner)
    assert asked(gateway, "FitVerdict") == ["fit-judge"]
    # Same model: nothing to judge again.
    assert client.get("/api/ai/settings/rejudge").json()["postings"] == 0

    patch_task(client, task="fit-judge", alias="candidate-haiku")
    preview = client.get("/api/ai/settings/rejudge").json()
    assert (preview["postings"], preview["alias"], preview["model"], preview["days"]) == (
        1,
        "candidate-haiku",
        "claude-haiku-5-5",
        1,
    )
    assert Decimal(preview["estimated_cost_usd"]) >= 0
    # Nothing moves until the count is confirmed, and a count that no longer holds is refused.
    rank_and_judge(owner)
    assert asked(gateway, "FitVerdict") == ["fit-judge"]
    wrong = client.post("/api/ai/settings/rejudge", data={"postings": 7}, content_type=JSON)
    assert wrong.status_code == 409
    done = client.post("/api/ai/settings/rejudge", data={"postings": 1}, content_type=JSON)
    assert done.json() == {"queued": 1}
    # Until it is judged again it keeps its score; then the new model gave it.
    assert score_of(owner, company.postings.get()).score is not None
    with tenant_context(owner.pk):
        PostingScore.objects.update(judged_at=None)  # a new day's allowance
    rank_and_judge(owner)
    assert asked(gateway, "FitVerdict") == ["fit-judge", "candidate-haiku"]
    assert client.get("/api/ai/settings/rejudge").json()["postings"] == 0


def test_verdicts_from_earlier_instructions_stand_until_the_owner_asks_to_judge_them_again(
    owner, company, gateway, client_for
):
    client = client_for(owner)
    with tenant_context(owner.pk):
        Profile.objects.create(soft={"judged_per_day": 5})
    make_posting(company)
    rank_and_judge(owner)
    # As it was judged before the judge was asked about the kind of work: other instructions,
    # so another input, whose answer is not one to reuse.
    with tenant_context(owner.pk):
        score = PostingScore.objects.get()
        earlier = {k: v for k, v in score.verdicts.items() if k not in ("role", "role_quote")}
        PostingScore.objects.update(prompt_version="fit-v1", verdicts=earlier)
        LlmCall.objects.filter(task="fit-judge").update(
            prompt_version="fit-v1", input_hash="0" * 64
        )
    before = client.get("/api/feed").json()["items"][0]
    assert before["role"] == "unknown"

    # It stands: not judged again by a run, and shown with the score it had.
    rank_and_judge(owner)
    assert asked(gateway, "FitVerdict") == ["fit-judge"]
    assert client.get("/api/feed").json()["items"][0]["score"] == before["score"]

    preview = client.get("/api/ai/settings/rejudge").json()
    assert (preview["postings"], preview["older_instructions"]) == (1, 1)
    done = client.post("/api/ai/settings/rejudge", data={"postings": 1}, content_type=JSON)
    assert done.json() == {"queued": 1}
    assert client.get("/api/ai/settings/rejudge").json()["postings"] == 0, "already in line"
    rank_and_judge(owner)
    assert asked(gateway, "FitVerdict") == ["fit-judge", "fit-judge"]
    after = client.get("/api/feed").json()["items"][0]
    assert (after["role"], after["role_quote"]) == ("same", "Data Analyst")
    with tenant_context(owner.pk):
        assert PostingScore.objects.get().prompt_version == judging.PROMPT_VERSION


def test_the_owner_tries_a_call_on_another_model_and_sees_both_answers(
    owner, company, gateway, client_for, make_user, django_capture_on_commit_callbacks
):
    client = client_for(owner)
    make_posting(company)
    rank_and_judge(owner)
    with tenant_context(owner.pk):
        verdict = LlmCall.objects.get(task="fit-judge")
    before = client.get(f"/api/ai/calls/{verdict.pk}").json()
    assert before["alternatives"] == []
    assert set(before["trial_costs"]) >= {"candidate-haiku", "candidate-sonnet"}
    # The same tokens cost a fortieth on Haiku of what they cost on Opus.
    assert Decimal(before["trial_costs"]["candidate-haiku"]) < Decimal(before["cost_usd"])

    url = f"/api/ai/settings/calls/{verdict.pk}/try"
    with django_capture_on_commit_callbacks(execute=True):
        tried = client.post(url, data={"alias": "candidate-haiku"}, content_type=JSON)
    assert tried.status_code == 202
    assert asked(gateway, "FitVerdict") == ["fit-judge", "candidate-haiku"]
    (other,) = client.get(f"/api/ai/calls/{verdict.pk}").json()["alternatives"]
    assert (other["alias"], other["same_input"]) == ("candidate-haiku", True)
    assert other["response"]["seniority"] == "match"
    # What the app uses did not change: the task still asks its own alias.
    assert client.get("/api/ai").json()["tasks"][1]["alias"] == "fit-judge"

    assert client.post(url, data={"alias": "embedder"}, content_type=JSON).status_code == 422
    member = client_for(make_user())
    assert member.post(url, data={"alias": "candidate-haiku"}, content_type=JSON).status_code == 403
    with tenant_context(owner.pk):
        batch = LlmCall.objects.create(
            task="company-tagger", entity_type="watch", entity_id=1,
            prompt_version="tags-v1", input_hash="h", outcome="ok",
        )  # fmt: skip
    untried = client.post(
        f"/api/ai/settings/calls/{batch.pk}/try",
        data={"alias": "candidate-haiku"},
        content_type=JSON,
    )
    assert untried.status_code == 409


def test_a_trial_names_its_effort_and_each_model_and_effort_is_asked_once(
    owner, company, gateway, client_for, settings, django_capture_on_commit_callbacks
):
    client = client_for(owner)
    make_posting(company)
    rank_and_judge(owner)
    own_effort = settings.LLM_TASKS["fit-judge"]["effort"]
    with tenant_context(owner.pk):
        verdict = LlmCall.objects.get(task="fit-judge")
    # Every call records the effort it asked for.
    assert client.get(f"/api/ai/calls/{verdict.pk}").json()["effort"] == own_effort
    url = f"/api/ai/settings/calls/{verdict.pk}/try"

    def trial(**body):
        with django_capture_on_commit_callbacks(execute=True):
            return client.post(url, data={"alias": "candidate-sonnet", **body}, content_type=JSON)

    def judged():
        return [(r.model, r.effort) for r in gateway.requests if r.output.__name__ == "FitVerdict"]

    assert trial(effort="high").status_code == 202
    assert trial(effort="xhigh").status_code == 202
    # The same model at the same effort already answered: its answer is used, at no cost.
    assert trial(effort="high").status_code == 202
    assert judged() == [
        ("fit-judge", own_effort),
        ("candidate-sonnet", "high"),
        ("candidate-sonnet", "xhigh"),
    ]
    others = client.get(f"/api/ai/calls/{verdict.pk}").json()["alternatives"]
    assert sorted((other["alias"], other["effort"]) for other in others) == [
        ("candidate-sonnet", "high"),
        ("candidate-sonnet", "xhigh"),
    ]
    # Without an effort, the task's own.
    assert trial().status_code == 202
    assert judged()[-1] == ("candidate-sonnet", own_effort)
    assert trial(effort="extreme").status_code == 422
    # What the app uses did not change.
    assert client.get("/api/ai").json()["tasks"][1]["alias"] == "fit-judge"


def test_an_answer_recorded_before_aliases_were_is_reused_by_the_default_alias(
    owner, company, gateway
):
    make_posting(company)
    rank_and_judge(owner)
    with tenant_context(owner.pk):
        LlmCall.objects.update(alias="")
        PostingScore.objects.update(prompt_version="", judged_at=None)
    rank_and_judge(owner)
    # Judged again, but the stored answer from the same alias was used: no new call.
    assert asked(gateway, "FitVerdict") == ["fit-judge"]


def info(spend, max_budget=20, **extra):
    payload = {
        "key": "sk-the-workers-own-key",
        "info": {
            "spend": spend,
            "max_budget": max_budget,
            "budget_reset_at": "2026-12-29T00:00:00Z",
            "models": ["extractor", "fit-judge"],
            **extra,
        },
    }
    return httpx2.MockTransport(lambda request: httpx2.Response(200, json=payload))


@pytest.fixture
def gateway_configured(settings, monkeypatch):
    settings.LLM_GATEWAY_URL = "http://litellm:4000/anthropic"
    monkeypatch.setenv("LLM_GATEWAY_KEY", "sk-the-workers-own-key")


def test_the_budget_is_read_from_the_gateway_and_the_key_is_never_kept(
    gateway_configured, make_user, client_for
):
    seen = []

    def answer(request):
        seen.append((str(request.url), request.headers["authorization"]))
        return info(4.5).handle_request(request)

    assert budget.check(httpx2.MockTransport(answer)) == {"read": 1, "warned": 0}
    # The gateway's own address, not the Anthropic route the app calls the model on.
    assert seen == [("http://litellm:4000/key/info", "Bearer sk-the-workers-own-key")]
    row = GatewayBudget.objects.get()
    assert (row.spend_usd, row.max_budget_usd, row.aliases, row.error) == (
        Decimal("4.5"),
        Decimal("20"),
        ["extractor", "fit-judge"],
        "",
    )
    stored = str(list(GatewayBudget.objects.values()))
    assert "sk-the-workers-own-key" not in stored
    shown = client_for(make_user()).get("/api/ai").json()["budget"]
    assert (Decimal(shown["spend_usd"]), Decimal(shown["max_budget_usd"])) == (Decimal("4.5"), 20)


def test_owners_are_told_once_when_four_fifths_of_the_budget_are_spent(
    gateway_configured, owner, make_user
):
    member = make_user()
    assert budget.check(info(15.9))["warned"] == 0
    assert budget.check(info(16.0))["warned"] == 1
    assert budget.check(info(18.0))["warned"] == 0, "once per budget period"
    with tenant_context(owner.pk):
        (told,) = Notification.objects.filter(kind="gateway_budget")
        assert told.link == "/operations/ai"
    with tenant_context(member.pk):
        assert not Notification.objects.filter(kind="gateway_budget").exists()


def test_a_budget_that_cannot_be_read_says_why_and_keeps_the_last_reading(
    gateway_configured, settings
):
    budget.check(info(3))
    failing = httpx2.MockTransport(lambda request: httpx2.Response(401, json={}))
    assert budget.check(failing) == {"read": 0, "warned": 0}
    row = GatewayBudget.objects.get()
    assert (row.error, row.spend_usd) == ("http_401", Decimal("3"))
    settings.LLM_GATEWAY_URL = ""
    budget.check(info(3))
    assert GatewayBudget.objects.get().error == "no_gateway"
