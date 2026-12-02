"""A user's own settings. The first tenant table.

Phase 0 needed one real per-user table so that row-level security, the meta-test and the
isolation suite run against something that ships (docs/adr/0003). Phase 1's first-run wizard
fills in the rest: filters, home location, notification preferences, and the user's tracks.

The JSON fields are validated on every read by the shapes in apps.profiles.settings; no profile
is ever defined in code (project rule 3).
"""

from __future__ import annotations

from typing import ClassVar

from django.db import models
from pgvector.django import VectorField

from apps.tenancy.models import TenantModel

DEFAULT_TIMEZONE = "America/Toronto"


class Profile(TenantModel):
    # IANA name. Reminders and quiet hours are computed in the user's own timezone.
    timezone = models.CharField(max_length=64, default=DEFAULT_TIMEZONE)
    # apps.profiles.settings.HardFilters and NotifySettings.
    hard = models.JSONField(default=dict, blank=True)
    notify = models.JSONField(default=dict, blank=True)
    # apps.profiles.settings.SoftSettings: weights and preferences the ranking reads. Empty
    # reads as the defaults, which is what every profile older than the ranking has.
    # The default is the database's too (as for every column added to a live table): during a
    # deploy the previous version is still running, knows nothing of this column, and must be
    # able to insert a row without it.
    soft = models.JSONField(
        default=dict, blank=True, db_default=models.Value({}, models.JSONField())
    )
    # Where the user commutes from: entered in the app only, never logged, never in a fixture.
    home_label = models.CharField(max_length=100, blank=True, default="")
    home_latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    home_longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    # When the first-run wizard was finished.
    onboarded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["user"], name="profiles_profile_one_per_user"),
        ]


class Track(TenantModel):
    """A kind of role the user is after. A posting is judged against the track it fits best."""

    name = models.CharField(max_length=100)
    target_titles = models.JSONField(default=list, blank=True)
    summary = models.TextField(blank=True, default="")
    # apps.profiles.settings.TrackFilters.
    filter_overrides = models.JSONField(default=dict, blank=True)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    # What the track is about, as a vector, for comparing with postings. With it: the model and
    # size that produced it, so that a change of either is noticed and it is made again, and a
    # hash of the text it was made from, so that an edited track is too.
    embedding = VectorField(null=True, blank=True)
    embedding_model = models.CharField(max_length=100, blank=True, default="", db_default="")
    embedding_dimensions = models.PositiveIntegerField(null=True, blank=True)
    embedding_text_hash = models.CharField(max_length=64, blank=True, default="", db_default="")

    def __str__(self) -> str:
        return f"track {self.pk}"


class SavedSearch(TenantModel):
    """A search a person asks an aggregator to repeat for them, once a day.

    What somebody searches for is their own business: the words stay in this per-user row and
    are never written to a shared table or a log. Only the postings that came back are shared.
    """

    name = models.CharField(max_length=100)
    # Keywords, as the aggregator takes them.
    what = models.CharField(max_length=200)
    where = models.CharField(max_length=100, blank=True, default="")
    # How far back a posting may have been published and still be asked for.
    max_days_old = models.PositiveSmallIntegerField(default=14)
    active = models.BooleanField(default=True)
    # When it is next due. Empty means now. In the database, not in the scheduler, which
    # forgets everything at each deploy.
    next_run_at = models.DateTimeField(null=True, blank=True)
    last_run_at = models.DateTimeField(null=True, blank=True)
    # Machine-readable: empty when the last run went well.
    last_error = models.CharField(max_length=32, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"saved search {self.pk}"


class SearchMatch(TenantModel):
    """A catalog posting one of the person's searches returned.

    Together with the companies a person follows, these rows are the only way anyone sees a
    posting from the shared catalog: nobody browses the whole of it.
    """

    saved_search = models.ForeignKey(SavedSearch, on_delete=models.CASCADE, related_name="matches")
    posting = models.ForeignKey(
        "postings.JobPosting", on_delete=models.CASCADE, related_name="search_matches"
    )
    # The search's words when it matched, so "why am I seeing this?" has an answer even after
    # the search is edited.
    query = models.CharField(max_length=200)
    first_matched_at = models.DateTimeField()
    last_matched_at = models.DateTimeField()

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(
                fields=["saved_search", "posting"], name="search_match_once_per_posting"
            ),
        ]

    def __str__(self) -> str:
        return f"match {self.pk} of search {self.saved_search_id}"


# What a person's own tag on a company may be: a sector, a word or two. Capitals are accepted
# and stored in lower case: the pattern is checked before the lowering.
TAG_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9 &+./-]*$"
MAX_TAGS = 5


class WatchOrigin(models.TextChoices):
    MANUAL = "manual", "Added by the person"
    AUTO = "auto", "Followed because a saved search found it"


class Focus(models.TextChoices):
    MORE = "more", "More"
    NORMAL = "normal", "Normal"
    LESS = "less", "Less"


class Watch(TenantModel):
    """A company the person follows. Its board's postings reach their feed.

    The company is shared; that this person follows it, how closely, and how they tag it, are
    theirs alone.
    """

    company = models.ForeignKey(
        "companies.Company", on_delete=models.CASCADE, related_name="watches"
    )
    # Why they follow it, in their own words.
    note = models.CharField(max_length=300, blank=True, default="")
    origin = models.CharField(
        max_length=8, choices=WatchOrigin.choices, default=WatchOrigin.MANUAL, db_default="manual"
    )
    # More: its postings are judged first and the score leans toward it. Less: the opposite.
    focus = models.CharField(
        max_length=8, choices=Focus.choices, default=Focus.NORMAL, db_default="normal"
    )
    # The person's own sector tags, which count for the domain match with the catalog's.
    tags = models.JSONField(
        default=list, blank=True, db_default=models.Value([], models.JSONField())
    )
    # What the model proposed, waiting for the person, with the words it rested on. Never
    # counted until accepted (project rule 4).
    suggested_tags = models.JSONField(
        default=list, blank=True, db_default=models.Value([], models.JSONField())
    )
    suggested_quote = models.CharField(max_length=300, blank=True, default="", db_default="")
    # When the model was last asked about this company, whatever it answered.
    tags_asked_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["user", "company"], name="watch_once_per_company"),
        ]

    def __str__(self) -> str:
        return f"watch {self.pk}"


class Unfollowed(TenantModel):
    """A company the person stopped following. Kept so that the companies a saved search
    finds are never followed for them again once they have said no (apps.sources.discovery)."""

    company = models.ForeignKey(
        "companies.Company", on_delete=models.CASCADE, related_name="unfollows"
    )
    # Its name reduced as apps.sources.linking does: the same employer found again on another
    # board is not followed for them either.
    name_key = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["user", "company"], name="unfollowed_once_per_company"),
        ]

    def __str__(self) -> str:
        return f"unfollowed {self.pk}"
