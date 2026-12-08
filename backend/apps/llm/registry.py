"""Every task the app asks a model to do, in words a person reads, and what schedules it.

The keys are the names calls are recorded under in `llm_calls`: the tasks of LLM_TASKS, and the
embedder, which is not a prompt but is paid for and recorded the same way. A test keeps this
list, LLM_TASKS and the schedule in agreement.
"""

from __future__ import annotations

from dataclasses import dataclass

from apps.llm.models import Origin

AUTOMATIC = frozenset({Origin.AUTOMATIC})
ASKED = frozenset({Origin.ASKED})
BOTH = AUTOMATIC | ASKED


@dataclass(frozen=True)
class AiTask:
    name: str
    label: str
    purpose: str
    # Who starts the work its calls are for: each has a daily limit of its own (ADR 0058). A
    # trial of another model is the owner's, whatever the task.
    origins: frozenset[Origin]
    # Scheduled tasks that make these calls. Empty when only a person's action does.
    operations: tuple[str, ...] = ()
    # Whether its model and effort can be chosen. The embedder's vectors are only comparable
    # with vectors from the same model and size, so changing it is a migration, not a setting.
    configurable: bool = True


AI_TASKS: dict[str, AiTask] = {
    task.name: task
    for task in (
        AiTask(
            "extractor",
            "Reading a posting",
            "Reads a posting once, for everyone who sees it: its requirements, stack, level, "
            "pay and office, each with the words it rests on. Also reads a posting you add, "
            "one you prepare an application for when the feed has not read it, and the "
            "questions of an application form you paste.",
            BOTH,
            ("ranking.rank", "postings.sweep_stalled_captures"),
        ),
        AiTask(
            "fit-judge",
            "Judging a posting against your experience",
            "Gives a verdict on each requirement against your experience bank, for the postings "
            "closest to your tracks, a few a day, and for an application you prepare. Code "
            "turns the verdicts into the score.",
            BOTH,
            ("ranking.rank",),
        ),
        AiTask(
            "email-classifier",
            "Reading an email",
            "Reads a message from a sender on your list into one kind (a rejection, an "
            "interview, …) with the words it rests on, to propose a change you approve.",
            AUTOMATIC,
            ("mail.read_waiting", "mailbox.poll"),
        ),
        AiTask(
            "writer",
            "Writing CV lines, cover letters and form answers",
            "Rewrites CV lines from your own bullets, and drafts cover letters and answers to "
            "an application form's questions, when you ask.",
            ASKED,
        ),
        AiTask(
            "bank-import",
            "Reading a CV into the experience bank",
            "Proposes roles and bullets from a document you upload, for you to review.",
            ASKED,
            ("experience.sweep_stalled_imports",),
        ),
        AiTask(
            "company-tagger",
            "Suggesting sector tags",
            "Suggests sector tags for companies you follow that have none, twenty to a call.",
            AUTOMATIC,
            ("profiles.suggest_tags",),
        ),
        AiTask(
            "office-finder",
            "Looking an office up on the web",
            "Searches a company's own site for its office in a city, when you ask from a "
            "question about an office. An address is offered only if the page's own words, as "
            "the search returns them, show it. Each search is billed on top of the tokens.",
            ASKED,
        ),
        AiTask(
            "embedder",
            "Ordering postings by closeness",
            "Turns postings and tracks into vectors, to judge the closest postings first.",
            AUTOMATIC,
            ("ranking.rank",),
            configurable=False,
        ),
    )
}


def tasks_of(operation: str) -> list[str]:
    """The model tasks a scheduled task makes calls for."""
    return [task.name for task in AI_TASKS.values() if operation in task.operations]
