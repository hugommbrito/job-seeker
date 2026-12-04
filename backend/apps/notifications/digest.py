"""The daily digest: once a day, from the hour the person chose, what is worth knowing today.

Three things, each left out when it is empty: the best postings judged since the last digest,
what is due on the board, and the interviews of the coming week. A day with nothing to say
sends nothing.

"Once a day" is the notification's dedupe key, which holds the person's own date: a second
run, a restart or two workers at once cannot send it twice. The scheduler only asks, every
quarter of an hour, whose hour has come; it keeps no timer that a deploy could lose.

A posting's title and an employer's name are text from outside. The digest is plain text on
every channel, so nothing in them can become markup.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from django.utils import timezone

from apps.applications.models import ApplicationEvent, EventKind
from apps.notifications import reminders
from apps.notifications.models import Notification
from apps.notifications.service import Senders, deliver_pending, notify
from apps.profiles.clock import user_zone
from apps.profiles.models import Profile
from apps.profiles.settings import NotifySettings, read
from apps.ranking.models import PostingScore, ScoreStage
from apps.ranking.pipeline import within_reach
from apps.tenancy.context import tenant_context

KIND = "digest"
BEST = 5
# A list longer than this is a page to open, not a message to read.
LINES = 8


@dataclass(frozen=True)
class Digest:
    title: str
    body: str


def _plural(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


def _one_line(text: str, limit: int = 120) -> str:
    return " ".join(text.split())[:limit]


def _section(heading: str, lines: list[str], total: int) -> str:
    shown = [heading, *(f"  {line}" for line in lines)]
    if total > len(lines):
        shown.append(f"  and {total - len(lines)} more")
    return "\n".join(shown)


def build(today: date, since: datetime, preferences: NotifySettings) -> Digest | None:
    """In a tenant context. The day's digest, or None when there is nothing to say."""
    best = list(
        PostingScore.objects.filter(
            stage=ScoreStage.JUDGED,
            eliminated=False,
            application__isnull=True,
            score__isnull=False,
            judged_at__gt=since,
            posting__closed_at__isnull=True,
        )
        .filter(within_reach())
        .select_related("posting", "posting__company")
        # Ties in the order the postings were found. A score's own id follows the order ranking
        # happened to read them in, which the database does not promise.
        .order_by("-score", "posting_id")[:BEST]
    )
    due = reminders.due(today, preferences)
    interviews = list(
        ApplicationEvent.objects.filter(
            kind=EventKind.INTERVIEW,
            occurred_on__gte=today,
            occurred_on__lt=today + timedelta(days=7),
            application__outcome="",
        )
        .select_related("application")
        .order_by("occurred_on", "id")
    )
    if not best and not due and not interviews:
        return None

    counts, sections = [], []
    if best:
        counts.append(_plural(len(best), "new posting", "new postings"))
        lines = []
        for score in best:
            posting = score.posting
            employer = posting.company_name or (posting.company.name if posting.company else "")
            where = f" at {_one_line(employer, 60)}" if employer else ""
            lines.append(f"{round(score.score or 0):>3}  {_one_line(posting.title)}{where}")
        sections.append(_section("New postings worth a look", lines, len(best)))
    if due:
        counts.append(_plural(len(due), "follow-up due", "follow-ups due"))
        lines = [
            f"- {_one_line(reminder.title)} ({_one_line(reminders._label(reminder.application))})"
            for reminder in due[:LINES]
        ]
        sections.append(_section("On your board", lines, len(due)))
    if interviews:
        counts.append(_plural(len(interviews), "interview this week", "interviews this week"))
        lines = [
            f"- {event.occurred_on:%a %b %-d}: {_one_line(reminders._label(event.application))}"
            for event in interviews[:LINES]
        ]
        sections.append(_section("Interviews in the next seven days", lines, len(interviews)))
    return Digest(title=f"Today: {', '.join(counts)}", body="\n\n".join(sections))


def send_due(user_id: int, senders: Senders, now: datetime | None = None) -> str:
    """Outside any tenant context. Send this person's digest if its hour has come and today's
    has not gone yet. Returns what happened, in a word, for the run's counts."""
    now = now or timezone.now()
    with tenant_context(user_id):
        profile = Profile.objects.filter(user_id=user_id).first()
        preferences = read(
            NotifySettings, profile.notify if profile else {}, f"profile of {user_id}"
        )
        if not preferences.daily_digest:
            return "off"
        local = now.astimezone(user_zone())
        if local.hour < preferences.digest_hour:
            return "not_yet"
        key = f"{KIND}:{local.date().isoformat()}"
        if Notification.objects.filter(dedupe_key=key).exists():
            return "already"
        last = Notification.objects.filter(kind=KIND).order_by("-created_at").first()
        # The first digest looks back a day, not over everything ever judged.
        since = last.created_at if last else now - timedelta(days=1)
        digest = build(local.date(), since, preferences)
        if digest is None:
            return "nothing"
        created = notify(
            kind=KIND, dedupe_key=key, title=digest.title, body=digest.body, link="/feed"
        )
        if created is None:
            # Another run got there first.
            return "already"
    deliver_pending(user_id, senders, now)
    return "sent"
