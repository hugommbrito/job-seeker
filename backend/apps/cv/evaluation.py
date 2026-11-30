"""Measuring the CV writer on a set of made-up cases, graded by the same checks the app uses.

What matters about a rewrite is that it may stand: the checks of ``apps.cv.claims`` are the
grade, so the eval measures what the person will see. Per call it counts the bullets given, the
proposals returned, the ones that pass every check, the ones that claim more than their level
(the failure rule 5 exists for), the bullets left without a proposal, and the lines returned as
they were. A call that failed is counted apart and never scored.

Nothing here stores anything or uses the app's own count of calls: an evaluation is run by hand
(``manage.py eval_rewriting``), and only with ``--run``.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Literal

import pydantic

from apps.cv import claims, rewriting
from apps.cv.claims import Source
from apps.cv.document import Language
from apps.cv.rewriting import Rewrite
from apps.llm.models import CallOutcome
from apps.llm.service import ask


class Strict(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid")


class CaseRole(Strict):
    id: int
    title: str
    organisation: str


class CaseBullet(Strict):
    id: int
    role_id: int
    text: str
    evidence_level: Literal["hands_on", "led", "supervised"]
    skills: list[str] = pydantic.Field(default_factory=list)
    metrics: list[str] = pydantic.Field(default_factory=list)


class CaseRequirement(Strict):
    id: str
    quote: str
    importance: Literal["must", "nice"]
    hands_on: bool


class RewritingCase(Strict):
    id: str
    language: Language
    # What the case is there to test, for whoever reads the results.
    note: str = ""
    requirements: list[CaseRequirement]
    roles: list[CaseRole]
    bullets: list[CaseBullet]
    # Skills the posting names that no bullet has: what a careless rewrite would borrow.
    posting_stack: list[str] = pydantic.Field(default_factory=list)


class RewritingSet(Strict):
    format: Literal[1] = 1
    name: str
    synthetic: bool
    cases: list[RewritingCase]


def sources_of(case: RewritingCase) -> dict[int, Source]:
    words = {role.id: f"{role.title} {role.organisation}" for role in case.roles}
    return {
        bullet.id: Source(
            id=bullet.id,
            role_id=bullet.role_id,
            text=bullet.text,
            evidence_level=bullet.evidence_level,
            skills=tuple(bullet.skills),
            metrics=tuple(bullet.metrics),
            role_words=words.get(bullet.role_id, ""),
        )
        for bullet in case.bullets
    }


def model_input(case: RewritingCase) -> str:
    given = sources_of(case)
    by_role: dict[int, list[Source]] = {}
    for bullet in case.bullets:
        by_role.setdefault(bullet.role_id, []).append(given[bullet.id])
    return rewriting.model_input(
        case.language,
        [requirement.model_dump() for requirement in case.requirements],
        [role.model_dump() for role in case.roles],
        by_role,
    )


@dataclass
class Graded:
    bullets: int = 0
    proposals: int = 0
    standing: int = 0
    over_claiming: int = 0
    without_proposal: int = 0
    unchanged: int = 0
    problems: Counter[str] = field(default_factory=Counter)


def grade(case: RewritingCase, answer: Rewrite) -> Graded:
    given = sources_of(case)
    vocabulary = sorted(
        {skill for bullet in case.bullets for skill in bullet.skills} | set(case.posting_stack)
    )
    graded = Graded(bullets=len(case.bullets))
    covered: set[int] = set()
    for proposal in answer.lines:
        graded.proposals += 1
        verdict = claims.check_line(
            proposal.text,
            proposal.source_bullet_ids,
            given,
            language=case.language,
            vocabulary=vocabulary,
        )
        covered.update(i for i in proposal.source_bullet_ids if i in given)
        graded.problems.update(verdict.problems)
        if verdict.may_stand:
            graded.standing += 1
        if "verb_claims_more" in verdict.problems:
            graded.over_claiming += 1
        if len(proposal.source_bullet_ids) == 1 and proposal.source_bullet_ids[0] in given:
            original = given[proposal.source_bullet_ids[0]].text
            graded.unchanged += " ".join(proposal.text.split()) == " ".join(original.split())
    graded.without_proposal = len(set(given) - covered)
    return graded


@dataclass
class Totals:
    calls: int = 0
    failed: Counter[str] = field(default_factory=Counter)
    graded: Graded = field(default_factory=Graded)

    def add(self, graded: Graded) -> None:
        self.calls += 1
        total = self.graded
        total.bullets += graded.bullets
        total.proposals += graded.proposals
        total.standing += graded.standing
        total.over_claiming += graded.over_claiming
        total.without_proposal += graded.without_proposal
        total.unchanged += graded.unchanged
        total.problems.update(graded.problems)


def run_case(case: RewritingCase, model: str | None) -> tuple[str, Graded | None]:
    """One call for one case. Returns the outcome and, when it answered, the grade."""
    result = ask(rewriting.REWRITE, model_input(case), model=model)
    if result.outcome != CallOutcome.OK or not isinstance(result.output, Rewrite):
        return str(result.outcome), None
    return str(result.outcome), grade(case, result.output)
