"""The experience bank: what a person has done, as roles and the bullets under each.

The ranking judges a posting against these rows, and a tailored CV is only ever assembled from
them (project rule 5: no invented experience). That is why every bullet states how the person
was involved, its evidence level, and why nothing reaches these tables without the person having
reviewed it: a row here is something they are prepared to say in an interview.

Dates keep the precision the person gave. A CV says "2021" or "March 2021", never a day, and
filling in the missing part would be inventing it; so a date is the text "2021" or "2021-03".
"""

from __future__ import annotations

from typing import ClassVar

from django.db import models

from apps.tenancy.models import TenantModel

# "2021" or "2021-03". Kept as text on purpose; see the module docstring.
PARTIAL_DATE = r"^[0-9]{4}(-(0[1-9]|1[0-2]))?$"


class RoleKind(models.TextChoices):
    WORK = "work", "Work"
    EDUCATION = "education", "Education"
    PROJECT = "project", "Project"
    VOLUNTEER = "volunteer", "Volunteer"
    OTHER = "other", "Other"


class EvidenceLevel(models.TextChoices):
    """How the person was involved in what a bullet describes.

    The distinction is the point of the bank: a posting that asks for hands-on years is not met
    by work the person oversaw, and a generated CV line never claims more than its sources do.
    """

    HANDS_ON = "hands_on", "Hands-on"
    LED = "led", "Led"
    SUPERVISED = "supervised", "Supervised"


class ExperienceRole(TenantModel):
    kind = models.CharField(max_length=12, choices=RoleKind.choices, default=RoleKind.WORK)
    title = models.CharField(max_length=200)
    organisation = models.CharField(max_length=200)
    location = models.CharField(max_length=200, blank=True, default="")
    started = models.CharField(max_length=7, blank=True, default="")
    ended = models.CharField(max_length=7, blank=True, default="")
    # Said outright, because an empty end date could also mean "not given".
    is_current = models.BooleanField(default=False)
    summary = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=models.Q(kind__in=RoleKind.values), name="experience_role_kind_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(started="") | models.Q(started__regex=PARTIAL_DATE),
                name="experience_role_started_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(ended="") | models.Q(ended__regex=PARTIAL_DATE),
                name="experience_role_ended_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(is_current=False) | models.Q(ended=""),
                name="experience_role_current_has_no_end",
            ),
        ]

    def __str__(self) -> str:
        return f"experience role {self.pk}"


class ExperienceBullet(TenantModel):
    role = models.ForeignKey(ExperienceRole, on_delete=models.CASCADE, related_name="bullets")
    text = models.TextField()
    # The quantities the bullet states ("40% faster", "a team of 6"), as the person wrote them.
    # A rewritten bullet may use only numbers that are here or in the text.
    metrics = models.JSONField(default=list, blank=True)
    skills = models.JSONField(default=list, blank=True)
    evidence_level = models.CharField(max_length=12, choices=EvidenceLevel.choices)
    # Ids of the user's tracks this bullet counts toward; empty means all of them. A plain list,
    # not a link table: an id whose track has since been removed is ignored wherever this is
    # read (apps.experience.bank.known_tracks), and ids are never reused.
    track_ids = models.JSONField(default=list, blank=True)
    # Order within the role, from 0. Also the order bullets are kept in when a CV runs long.
    position = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=models.Q(evidence_level__in=EvidenceLevel.values),
                name="experience_bullet_evidence_level_valid",
            ),
        ]
        indexes: ClassVar = [models.Index(fields=["role", "position"])]

    def __str__(self) -> str:
        return f"experience bullet {self.pk}"


class ImportKind(models.TextChoices):
    CV = "cv", "CV"
    PROFILE_EXPORT = "profile_export", "Profile export"
    OTHER = "other", "Other"


class ImportStatus(models.TextChoices):
    PENDING = "pending", "Being read"
    PROPOSED = "proposed", "Ready for review"
    # The document could not be read, or the model was not asked, failed or refused. The bank
    # is filled in by hand; whatever text was read stays available to copy from.
    NOT_EVALUATED = "not_evaluated", "Not evaluated"
    SAVED = "saved", "Reviewed and saved"


class ExperienceImport(TenantModel):
    """A document a person asked to have read into their bank, and what was proposed from it.

    The proposal is only ever a proposal: saving it is a separate act by the person, who sends
    back the roles and bullets they decided to keep. The row outlives that, because comparing
    what two documents say about the same role is a later feature's input.
    """

    kind = models.CharField(max_length=16, choices=ImportKind.choices, default=ImportKind.CV)
    filename = models.CharField(max_length=200, blank=True, default="")
    # The upload itself, kept only until the worker has taken its text.
    content = models.BinaryField(null=True, blank=True)
    # What was read from the file, or pasted: what the model is given and its answer is checked
    # against. The person's own document, still only ever rendered as text.
    text = models.TextField(blank=True, default="")
    status = models.CharField(
        max_length=16, choices=ImportStatus.choices, default=ImportStatus.PENDING
    )
    # Why there is no proposal: a reason from apps.experience.reading, an outcome of apps.llm,
    # or "stalled". Machine-readable.
    error = models.CharField(max_length=32, blank=True, default="")
    # apps.experience.importing.ReviewedProposal.
    proposal = models.JSONField(null=True, blank=True)
    saved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints: ClassVar = [
            models.CheckConstraint(
                condition=models.Q(kind__in=ImportKind.values), name="experience_import_kind_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=ImportStatus.values),
                name="experience_import_status_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"experience import {self.pk}"


class AuditMark(TenantModel):
    """A difference between the person's sources that they looked at and ticked off.

    The differences themselves are not stored: they are worked out from the bank and the
    documents each time (``apps.experience.audit``), so one fixed at its source simply stops
    appearing. What is kept is only the tick, by the difference's key, which names the values
    that differ; a tick therefore never carries over to a new difference.
    """

    key = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["user", "key"], name="audit_mark_once"),
        ]

    def __str__(self) -> str:
        return f"audit mark {self.pk}"
