"""A person's model calls, as the AI usage pages show them: totals, days, and each call."""

from __future__ import annotations

import re
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from django.conf import settings
from django.utils import timezone

from apps.accounts.models import Role
from apps.llm.models import LlmCall
from apps.llm.registry import AI_TASKS
from apps.profiles.models import Profile
from apps.tenancy.context import tenant_context

pytestmark = pytest.mark.django_db

GATEWAY_CONFIG = Path(__file__).resolve().parents[2] / "infra" / "litellm" / "config.yaml"


def call(user, task="fit-judge", outcome="ok", ago=timedelta(hours=1), **fields):
    with tenant_context(user.pk):
        made = LlmCall.objects.create(
            task=task,
            entity_type=fields.pop("entity_type", "posting_score"),
            entity_id=fields.pop("entity_id", 1),
            prompt_version="fit-v1",
            input_hash=f"{task}-{outcome}-{LlmCall.objects.count()}",
            model=fields.pop("model", "claude-opus-5-5"),
            outcome=outcome,
            **fields,
        )
        LlmCall.objects.filter(pk=made.pk).update(created_at=timezone.now() - ago)
    return made


def test_the_registry_the_tasks_the_schedule_and_the_gateway_agree():
    assert set(AI_TASKS) == set(settings.LLM_TASKS) | {"embedder"}
    for task in AI_TASKS.values():
        assert set(task.operations) <= set(settings.SCHEDULED_TASKS), task.name
    # Each alias with the model behind it, as the gateway's configuration has them.
    text = GATEWAY_CONFIG.read_text()
    pairs = dict(re.findall(r"- model_name: (\S+)\n\s+litellm_params:\n\s+model: \w+/(\S+)", text))
    assert pairs == settings.LLM_GATEWAY_ALIASES


def test_the_overview_counts_the_last_day_and_month_by_how_calls_ended(make_user, client_for):
    person = make_user()
    with tenant_context(person.pk):
        Profile.objects.create(soft={"judged_per_day": 25})
    call(person, input_tokens=1000, cache_read_input_tokens=3000, output_tokens=400,
         estimated_cost_usd=Decimal("0.05"), latency_ms=8000)  # fmt: skip
    call(person, input_tokens=1000, output_tokens=200, estimated_cost_usd=Decimal("0.03"),
         latency_ms=6000)  # fmt: skip
    call(person, outcome="refused", error="cyber", estimated_cost_usd=Decimal("0.01"))
    call(person, outcome="over_budget", error="over_budget")
    call(person, task="email-classifier", estimated_cost_usd=Decimal("0.02"))
    call(person, ago=timedelta(days=3), estimated_cost_usd=Decimal("0.04"))
    call(person, ago=timedelta(days=40), estimated_cost_usd=Decimal("9"))

    body = client_for(person).get("/api/ai").json()
    judge = next(task for task in body["tasks"] if task["name"] == "fit-judge")
    assert (judge["alias"], judge["model"], judge["effort"], judge["paused"]) == (
        "fit-judge",
        "claude-opus-5-5",
        "medium",
        False,
    )
    assert judge["operations"] == ["ranking.rank"]
    day = judge["last_day"]
    assert (day["calls"], day["billed"], day["answered"], day["failed"], day["not_sent"]) == (
        4, 3, 2, 1, 1,
    )  # fmt: skip
    assert day["errors"] == {"cyber": 1, "over_budget": 1}
    assert Decimal(day["cost_usd"]) == Decimal("0.09")
    # 3000 of the 5000 prompt tokens came from the cache; the refusal's cost counts too.
    assert day["cache_hit_rate"] == 0.6
    assert Decimal(day["cost_per_answer"]) == Decimal("0.045")
    assert day["average_latency_ms"] == 7000
    month = judge["last_month"]
    assert (month["answered"], Decimal(month["cost_usd"])) == (3, Decimal("0.13"))

    assert body["limits"] == {
        "daily_calls": settings.LLM_DAILY_CALLS_PER_USER,
        "daily_calls_used": 4,
        "judged_per_day": 25,
    }
    # Each task's own limits, apart for the schedule's work and for what a person asks for.
    assert judge["per_day"] == [
        {"origin": "automatic", "limit": None, "used": 3},
        {"origin": "asked", "limit": None, "used": 0},
    ]
    mail = next(task for task in body["tasks"] if task["name"] == "email-classifier")
    assert mail["per_day"] == [{"origin": "automatic", "limit": 40, "used": 1}]
    writer = next(task for task in body["tasks"] if task["name"] == "writer")
    assert writer["per_day"] == [{"origin": "asked", "limit": None, "used": 0}]
    assert body["last_day"]["calls"] == 5
    embedder = next(task for task in body["tasks"] if task["name"] == "embedder")
    assert (embedder["configurable"], embedder["model"]) == (False, "text-embedding-3-large")
    assert embedder["per_day"] == []


def test_the_history_lists_every_day_in_the_persons_own_time_zone(make_user, client_for):
    person = make_user()
    with tenant_context(person.pk):
        Profile.objects.create(timezone="America/Toronto")
    call(person, ago=timedelta(days=2), estimated_cost_usd=Decimal("0.05"))
    call(person, outcome="error", ago=timedelta(days=2))
    call(person, task="writer", ago=timedelta(days=2))

    body = client_for(person).get("/api/ai/history?task=fit-judge&days=7").json()
    days = body["days"]
    assert len(days) == 7
    assert [entry["day"] for entry in days] == sorted(entry["day"] for entry in days)
    busy = [entry for entry in days if entry["answered"] or entry["failed"]]
    assert len(busy) == 1
    assert (busy[0]["answered"], busy[0]["failed"], Decimal(busy[0]["cost_usd"])) == (
        1,
        1,
        Decimal("0.05"),
    )
    assert client_for(person).get("/api/ai/history?task=nonsense").status_code == 404


def test_calls_come_newest_first_a_page_at_a_time_and_each_with_its_answer(make_user, client_for):
    person = make_user()
    made = [call(person, entity_id=n, response={"seniority": "match"}) for n in range(3)]
    client = client_for(person)
    first = client.get("/api/ai/calls?task=fit-judge&limit=2").json()
    assert [item["id"] for item in first["items"]] == [made[2].pk, made[1].pk]
    rest = client.get(f"/api/ai/calls?task=fit-judge&before={first['next_before']}").json()
    assert ([item["id"] for item in rest["items"]], rest["next_before"]) == ([made[0].pk], None)

    detail = client.get(f"/api/ai/calls/{made[0].pk}").json()
    assert (detail["response"], detail["entity_type"], detail["entity_id"]) == (
        {"seniority": "match"},
        "posting_score",
        0,
    )


def test_a_persons_calls_are_theirs_alone(make_user, client_for):
    person, other = make_user(), make_user()
    mine = call(person, estimated_cost_usd=Decimal("0.05"))
    client = client_for(other)
    assert client.get(f"/api/ai/calls/{mine.pk}").status_code == 404
    assert client.get("/api/ai/calls").json()["items"] == []
    assert client.get("/api/ai").json()["last_day"]["calls"] == 0
    guest = client_for(make_user(role=Role.DEMO))
    assert guest.get("/api/ai").status_code == 200


def test_an_operation_names_the_model_tasks_it_calls(make_user, client_for):
    owner = make_user(role=Role.OWNER)
    tasks = client_for(owner).get("/api/operations").json()["tasks"]
    by_name = {task["name"]: task["model_tasks"] for task in tasks}
    assert by_name["ranking.rank"] == ["extractor", "fit-judge", "embedder"]
    assert by_name["profiles.suggest_tags"] == ["company-tagger"]
    assert by_name["sources.poll_boards"] == []


def test_the_dashboard_sums_a_period_by_day_hour_task_model_work_and_origin(make_user, client_for):
    person = make_user()
    call(person, estimated_cost_usd=Decimal("0.05"), input_tokens=900)
    call(person, task="writer", origin="asked", entity_type="cv_build", alias="writer",
         estimated_cost_usd=Decimal("0.20"))  # fmt: skip
    call(person, task="extractor", outcome="over_budget", entity_type="job_posting", model="",
         alias="extractor")  # fmt: skip
    call(person, task="embedder", entity_type="embedding_batch", model="text-embedding-3-large",
         estimated_cost_usd=Decimal("0.001"))  # fmt: skip
    # Before the period: counted only in the one it is compared with.
    call(person, ago=timedelta(days=10), estimated_cost_usd=Decimal("0.03"))
    # Someone else's calls are never counted.
    call(make_user(), estimated_cost_usd=Decimal("5"))

    client = client_for(person)
    body = client.get("/api/ai/dashboard", {"days": 7}).json()
    assert len(body["daily"]) == 7
    period, previous = body["totals"], body["previous"]
    assert (period["calls"], period["billed"], period["not_sent"]) == (4, 3, 1)
    assert Decimal(period["cost_usd"]) == Decimal("0.251")
    assert (previous["answered"], Decimal(previous["cost_usd"])) == (1, Decimal("0.03"))
    assert sum(day["automatic_calls"] for day in body["daily"]) == 2
    assert sum(day["asked_calls"] for day in body["daily"]) == 1
    assert sum(Decimal(day["asked_cost_usd"]) for day in body["daily"]) == Decimal("0.20")
    assert len(body["hours"]) == 24
    assert sum(hour["automatic"] + hour["asked"] for hour in body["hours"]) == 3

    groups = body["groups"]
    assert [row["key"] for row in groups["work"]] == ["cvs", "feed"]
    feed = groups["work"][1]
    assert (feed["calls"], feed["answered"], feed["not_sent"]) == (3, 2, 1)
    assert [(row["key"], Decimal(row["cost_usd"])) for row in groups["origin"]] == [
        ("asked", Decimal("0.20")),
        ("automatic", Decimal("0.051")),
    ]
    assert groups["origin"][0]["label"] == "When you ask"
    assert groups["task"][0]["label"] == "Writing CV lines, cover letters and form answers"
    # A call not sent is listed under the model its alias names.
    models = {row["key"]: row for row in groups["model"]}
    assert models["claude-opus-5-5"]["not_sent"] == 1
    assert models["text-embedding-3-large"]["calls"] == 1

    assert client.get("/api/ai/dashboard", {"days": 5}).status_code == 422
