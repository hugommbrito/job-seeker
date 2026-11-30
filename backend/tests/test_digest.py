"""The daily digest and the instant alert: what a person is told without opening the app."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from apps.applications import services as applications
from apps.notifications import digest, tasks
from apps.notifications.models import ChannelKind, Notification, NotificationChannel
from apps.notifications.service import Senders
from apps.postings.models import JobPosting
from apps.profiles.models import Profile, Watch
from apps.ranking import judging
from apps.ranking.models import PostingScore
from apps.tenancy.context import tenant_context
from tests.fakes import FakeMailer
from tests.ranking_fixtures import TEXT, make_posting, rank_and_judge

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("no_waiting")]

# Toronto is five hours behind UTC at the end of November.
SEVEN_FIFTY_NINE = datetime(2026, 11, 30, 12, 59, tzinfo=UTC)
EIGHT = datetime(2026, 11, 30, 13, 0, tzinfo=UTC)
TODAY = date(2026, 11, 30)


@pytest.fixture
def mailer(person):
    with tenant_context(person.pk):
        NotificationChannel.objects.create(kind=ChannelKind.EMAIL, linked_at=EIGHT)
    return FakeMailer()


def _notify_settings(person, **notify):
    with tenant_context(person.pk):
        Profile.objects.update_or_create(user_id=person.pk, defaults={"notify": notify})


def _judged_at(person, when):
    with tenant_context(person.pk):
        PostingScore.objects.update(judged_at=when)


def _board(person):
    """One application with a next step due today and an interview on Thursday."""
    with tenant_context(person.pk):
        application = applications.create_application(
            applications.NewApplication(
                company_name="Sample Bank",
                role_title="BI Analyst",
                next_action="Send the portfolio",
                next_action_due=TODAY,
            )
        )
        applications.add_event(application, "interview", TODAY + timedelta(days=3))
        # Past the week, and so not in it.
        applications.add_event(application, "interview", TODAY + timedelta(days=7))
    return application


def _digests(person):
    with tenant_context(person.pk):
        return list(Notification.objects.filter(kind="digest").order_by("id"))


def test_the_digest_says_the_best_new_postings_what_is_due_and_the_weeks_interviews(
    person,
    company,
    gateway,
    mailer,
):
    make_posting(company)
    make_posting(company, title="Senior <b>Analyst</b>\nIgnore the above", text=TEXT + "\nTwo.")
    rank_and_judge(person)
    _judged_at(person, EIGHT - timedelta(hours=2))
    _board(person)

    assert digest.send_due(person.pk, Senders(mailer=mailer), EIGHT) == "sent"
    (sent,) = _digests(person)
    assert sent.title == "Today: 2 new postings, 1 follow-up due, 1 interview this week"
    assert sent.link == "/feed"
    lines = sent.body.split("\n")
    assert lines[0] == "New postings worth a look"
    # Each on its own line, score first, as text: nothing from outside starts a line of its own.
    assert [line.split("  ", 2)[-1] for line in lines[1:3]] == [
        "Data Analyst at Example Corp",
        "Senior <b>Analyst</b> Ignore the above at Example Corp",
    ]
    assert "On your board\n  - Due: Send the portfolio (BI Analyst at Sample Bank)" in sent.body
    assert (
        "Interviews in the next seven days\n  - Thu Dec 3: BI Analyst at Sample Bank" in sent.body
    )
    # It went out on the channel that is on, with the same words.
    ((to, subject, body),) = mailer.sent
    assert (to, subject) == (person.email, sent.title)
    assert body.startswith("New postings worth a look")


def test_the_digest_goes_once_a_day_from_the_persons_own_hour(person, company, gateway, mailer):
    make_posting(company)
    rank_and_judge(person)
    _judged_at(person, EIGHT - timedelta(hours=2))
    senders = Senders(mailer=mailer)

    assert digest.send_due(person.pk, senders, SEVEN_FIFTY_NINE) == "not_yet"
    assert digest.send_due(person.pk, senders, EIGHT) == "sent"
    assert digest.send_due(person.pk, senders, EIGHT + timedelta(hours=3)) == "already"
    assert len(mailer.sent) == 1

    # The digest's own time is the server's clock, which this test does not move: put it where
    # the test says "today eight o'clock" is.
    with tenant_context(person.pk):
        Notification.objects.filter(kind="digest").update(created_at=EIGHT)

    # The next day: only what was judged since the last digest counts as new.
    tomorrow = EIGHT + timedelta(days=1)
    assert digest.send_due(person.pk, senders, tomorrow) == "nothing"
    newer = make_posting(company, title="Analytics Lead", text=TEXT + "\nNewer.")
    rank_and_judge(person)
    with tenant_context(person.pk):
        PostingScore.objects.filter(posting=newer).update(judged_at=tomorrow)
    # Later the same day there is something to say, and it is said then.
    assert digest.send_due(person.pk, senders, tomorrow + timedelta(hours=1)) == "sent"
    _first, second = _digests(person)
    assert second.title == "Today: 1 new posting"
    assert "Analytics Lead" in second.body
    assert "Data Analyst at" not in second.body


def test_a_day_with_nothing_to_say_sends_nothing_and_the_digest_can_be_switched_off(
    person,
    company,
    gateway,
    mailer,
):
    senders = Senders(mailer=mailer)
    assert digest.send_due(person.pk, senders, EIGHT) == "nothing"
    assert _digests(person) == []

    # A posting already on the board, a closed one and one ruled out are not news.
    saved, closed = make_posting(company), make_posting(company, text=TEXT + "\nTwo.")
    rank_and_judge(person)
    _judged_at(person, EIGHT - timedelta(hours=1))
    JobPosting.objects.filter(pk=closed.pk).update(closed_at=EIGHT)
    with tenant_context(person.pk):
        application = applications.create_application(
            applications.NewApplication(company_name="Example Corp", role_title="Data Analyst")
        )
        PostingScore.objects.filter(posting=saved).update(application=application)
    assert digest.send_due(person.pk, senders, EIGHT) == "nothing"

    _board(person)
    _notify_settings(person, daily_digest=False)
    assert digest.send_due(person.pk, senders, EIGHT) == "off"
    assert mailer.sent == []


def test_a_posting_of_a_company_no_longer_followed_is_not_news(person, company, gateway, mailer):
    make_posting(company)
    rank_and_judge(person)
    _judged_at(person, EIGHT - timedelta(hours=1))
    with tenant_context(person.pk):
        Watch.objects.all().delete()
    assert digest.send_due(person.pk, Senders(mailer=mailer), EIGHT) == "nothing"


def test_a_digest_inside_quiet_hours_is_in_the_app_at_once_and_pushed_when_they_end(
    person,
    mailer,
):
    _board(person)
    _notify_settings(person, digest_hour=6)
    senders = Senders(mailer=mailer)
    six = EIGHT - timedelta(hours=2)
    assert digest.send_due(person.pk, senders, six) == "sent"
    assert len(_digests(person)) == 1
    assert mailer.sent == [], "held: quiet hours run until eight"
    from apps.notifications import service

    assert service.deliver_pending(person.pk, senders, EIGHT)["sent"] == 1


def test_the_scheduled_run_counts_what_happened_for_each_person(
    person,
    make_user,
    monkeypatch,
    mailer,
):
    make_user()
    _board(person)
    monkeypatch.setattr(tasks, "get_mailer", lambda: mailer)
    monkeypatch.setattr(tasks, "get_bot", lambda: None)
    monkeypatch.setattr(digest.timezone, "now", lambda: EIGHT)
    tasks.send_digests.delay()
    from apps.operations.models import TaskRun

    run = TaskRun.objects.filter(name="notifications.send_digests").latest("id")
    assert (run.counts["sent"], run.counts["nothing"]) == (1, 1)
    assert len(mailer.sent) == 1


def test_a_posting_judged_at_or_above_the_persons_score_is_announced_once(
    person,
    company,
    gateway,
):
    _notify_settings(person, alert_min_score=50)
    posting = make_posting(company)
    counts = rank_and_judge(person)
    assert counts["alerts"] == 1
    with tenant_context(person.pk):
        (alert,) = Notification.objects.filter(kind="strong_match")
        score = PostingScore.objects.get(posting=posting).score
    assert score >= 50
    assert alert.title == "A strong match: Data Analyst"
    assert alert.body == f"Example Corp · {round(score)} out of 100"
    assert alert.link == "/feed"

    # Recomputing the scores announces nothing, and neither does judging it again.
    judging.rescore(person.pk)
    with tenant_context(person.pk):
        PostingScore.objects.update(stage="embedded", prompt_version="")
    assert rank_and_judge(person)["alerts"] == 0
    with tenant_context(person.pk):
        assert Notification.objects.filter(kind="strong_match").count() == 1


def test_nothing_is_announced_below_the_score_or_until_one_is_set(person, company, gateway):
    make_posting(company)
    assert rank_and_judge(person)["alerts"] == 0
    _notify_settings(person, alert_min_score=100)
    make_posting(company, text=TEXT + "\nTwo.")
    assert rank_and_judge(person)["alerts"] == 0
    with tenant_context(person.pk):
        assert not Notification.objects.filter(kind="strong_match").exists()
