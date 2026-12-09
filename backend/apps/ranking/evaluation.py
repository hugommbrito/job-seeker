"""Calibration: measuring the ranking against what the person themselves said of each posting.

Three parts (implementation plan, section 5.6):

- **A frozen set.** The person's labels with everything a score depends on, copied on one day:
  each posting's text and fields, the evidence and settings it is judged with, and the facts a
  score takes from the catalog and the calendar. A set is a file. It is the person's data, so
  it lives outside the repository; the synthetic ones in `evals/` are the exception.
- **A run.** Each case goes through the same steps a real posting does, made of the same
  functions: the filters, the reading, the filters again, the verdicts, the checks in code,
  the score. Only two things differ from the app: nothing is stored, and no stored answer is
  reused, because the point is to ask several times and see how much the answer moves.
- **The numbers.** Precision among the first k, rank correlation with the labels, agreement on
  the must-haves, and how often a must-have was called met when the person said otherwise.
  Each with an interval from a bootstrap over the cases, and, for a candidate model, the
  interval of its difference from the baseline over the very same resampled cases.

A case whose model call failed is left out of that repeat and counted, never scored as zero:
a gateway that was down says nothing about how good the ranking is.
"""

from __future__ import annotations

import math
import random
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

import pydantic
from django.utils import timezone

from apps.geo.distance import Point
from apps.geo.index import StopIndex
from apps.llm.config import Spec, spec_for
from apps.llm.gateway import GatewayResult
from apps.llm.models import BILLED, CallOutcome
from apps.llm.pricing import estimate
from apps.llm.service import ModelTask, ask
from apps.postings.models import JobPosting
from apps.postings.services import content_hash
from apps.profiles.models import Focus, Track, Watch
from apps.profiles.settings import HardFilters, SoftSettings, TrackFilters
from apps.ranking import extraction as extracting
from apps.ranking import judging, scoring
from apps.ranking.evidence import EvidenceBullet, RoleEvidence, evidence_for
from apps.ranking.facts import PostingFacts, facts_of
from apps.ranking.models import GoldenLabel, PostingScore, Stratum
from apps.ranking.pipeline import (
    Person,
    TrackView,
    facts_with,
    filter_for,
    load_person,
    with_office,
)
from apps.tenancy.context import tenant_context

# A label of 4 or 5 is a posting the person would want to see near the top.
RELEVANT_FROM = 4
VERDICT_RANK = {"missing": 0, "partial": 1, "met": 2}
# Failures of the service, not of the model's answer: the next case would fail the same way.
SERVICE_FAILURES = frozenset(
    {CallOutcome.UNAVAILABLE, CallOutcome.ERROR, CallOutcome.DENIED, CallOutcome.OVER_BUDGET}
)


# --- The frozen set


class Strict(pydantic.BaseModel):
    model_config = pydantic.ConfigDict(extra="forbid")


class FrozenBullet(Strict):
    id: int
    text: str
    evidence_level: str
    skills: list[str] = []


class FrozenRole(Strict):
    heading: str
    bullets: list[FrozenBullet] = []


class FrozenTrack(Strict):
    id: int
    name: str
    overrides: TrackFilters = TrackFilters()
    evidence: list[FrozenRole]


class FrozenPerson(Strict):
    hard: HardFilters = HardFilters()
    soft: SoftSettings = SoftSettings()
    # Latitude and longitude. Left out unless the set was frozen with it asked for.
    home: tuple[float, float] | None = None
    skills: list[str] = []
    default_currency: str = "CAD"
    tracks: list[FrozenTrack] = pydantic.Field(min_length=1)


class FrozenPosting(Strict):
    id: int
    source: str = ""
    title: str
    company_name: str = ""
    description_text: str
    location_text: str = ""
    locations: list[str] = []
    city: str = ""
    workplace_type: str = "unknown"
    employment_type: str = "unknown"
    salary_min: Decimal | None = None
    salary_max: Decimal | None = None
    salary_currency: str = ""
    salary_period: str = "unknown"
    salary_origin: str = "none"
    ai_screening: str = "unknown"
    posted_at: datetime
    # The company's located office in the posting's city, when there was one.
    office: tuple[float, float] | None = None
    reposts: int = 0
    company_tags: list[str] = []
    # The person's own view of the company when the set was frozen.
    own_tags: list[str] = []
    focus: Focus = Focus.NORMAL


class LabelledMustHave(Strict):
    quote: str
    verdict: Literal["met", "partial", "missing"]


class FrozenCase(Strict):
    posting: FrozenPosting
    fit: int = pydantic.Field(ge=1, le=5)
    must_haves: list[LabelledMustHave] = []
    stratum: Stratum
    # The track the ranking had put it closest to, when it had.
    track_id: int | None = None


class FrozenSet(Strict):
    format: Literal[1] = 1
    name: str = pydantic.Field(min_length=1, max_length=60)
    frozen_at: datetime
    # True for the made-up sets kept in the repository, which say nothing about a real person.
    synthetic: bool = False
    person: FrozenPerson
    cases: list[FrozenCase] = pydantic.Field(min_length=1)


class NothingToFreeze(ValueError):
    """The person has no labels, or no track to judge against."""


def freeze(user_id: int, name: str, default_currency: str, *, with_home: bool = False) -> FrozenSet:
    """Copy the person's labels and all a score depends on. Reads only; call it outside any
    tenant context."""
    with tenant_context(user_id):
        person = load_person(user_id)
        tracks = [
            FrozenTrack(
                id=track.pk,
                name=track.name,
                overrides=next(view.overrides for view in person.tracks if view.id == track.pk),
                evidence=[
                    FrozenRole(
                        heading=role.heading,
                        bullets=[
                            FrozenBullet(
                                id=bullet.id,
                                text=bullet.text,
                                evidence_level=bullet.evidence_level,
                                skills=list(bullet.skills),
                            )
                            for bullet in role.bullets
                        ],
                    )
                    for role in evidence_for(track)
                ],
            )
            for track in Track.objects.filter(active=True).order_by("id")
        ]
        if not tracks:
            raise NothingToFreeze("no active track to judge against")
        labels = list(
            GoldenLabel.objects.select_related("posting", "posting__company").order_by("posting_id")
        )
        if not labels:
            raise NothingToFreeze("no labels yet")
        track_of = dict(
            PostingScore.objects.filter(
                posting_id__in=[label.posting_id for label in labels]
            ).values_list("posting_id", "track_id")
        )
        followed = {
            company_id: (Focus(focus), list(tags))
            for company_id, focus, tags in Watch.objects.values_list("company_id", "focus", "tags")
        }
        cases = []
        for label in labels:
            posting = label.posting
            focus, own_tags = followed.get(posting.company_id or 0, (Focus.NORMAL, []))
            facts = with_office(facts_of(posting, default_currency), posting)
            around = judging.surroundings_of(posting)
            cases.append(
                FrozenCase(
                    posting=FrozenPosting(
                        id=posting.pk,
                        source=posting.source,
                        title=posting.title,
                        company_name=posting.company_name
                        or (posting.company.name if posting.company else ""),
                        description_text=posting.description_text,
                        location_text=posting.location_text,
                        locations=list(posting.locations),
                        city=posting.city,
                        workplace_type=posting.workplace_type,
                        employment_type=posting.employment_type,
                        salary_min=posting.salary_min,
                        salary_max=posting.salary_max,
                        salary_currency=posting.salary_currency,
                        salary_period=posting.salary_period,
                        salary_origin=posting.salary_origin,
                        ai_screening=posting.ai_screening,
                        posted_at=around.posted_at,
                        office=(facts.office.latitude, facts.office.longitude)
                        if facts.office
                        else None,
                        reposts=around.reposts,
                        company_tags=around.company_tags,
                        own_tags=own_tags,
                        focus=focus,
                    ),
                    fit=label.fit,
                    must_haves=[
                        LabelledMustHave(quote=entry["quote"], verdict=entry["verdict"])
                        for entry in label.requirements
                    ],
                    stratum=Stratum(label.stratum),
                    track_id=track_of.get(posting.pk),
                )
            )
        return FrozenSet(
            name=name,
            frozen_at=timezone.now(),
            person=FrozenPerson(
                hard=person.hard,
                soft=person.soft,
                home=(person.home.latitude, person.home.longitude)
                if with_home and person.home
                else None,
                skills=sorted(judging.person_skills(person)),
                default_currency=default_currency,
                tracks=tracks,
            ),
            cases=cases,
        )


# --- A run


@dataclass(frozen=True)
class Variant:
    """A name, and the gateway alias to ask for each task where it is not the app's own."""

    name: str
    models: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Call:
    task: str
    outcome: str
    model: str
    input_tokens: int
    output_tokens: int
    cache_write: int
    cache_read: int
    latency_ms: int | None

    @property
    def cost(self) -> Decimal | None:
        if self.outcome not in BILLED:
            return Decimal(0)
        return estimate(
            self.model,
            input_tokens=self.input_tokens,
            output_tokens=self.output_tokens,
            cache_write=self.cache_write,
            cache_read=self.cache_read,
        )


def _call(task: str, result: GatewayResult) -> Call:
    usage = result.usage
    return Call(
        task=task,
        outcome=str(result.outcome),
        model=result.model,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_write=usage.cache_creation_input_tokens,
        cache_read=usage.cache_read_input_tokens,
        latency_ms=result.latency_ms,
    )


@dataclass(frozen=True)
class CaseRun:
    posting_id: int
    # "judged", "ruled_out", or the reason no answer could be used.
    outcome: str
    score: float | None = None
    components: dict[str, float | None] = field(default_factory=dict)
    # The verdict on every requirement the reading found, by the posting's words.
    verdicts: dict[str, str] = field(default_factory=dict)
    calls: tuple[Call, ...] = ()

    @property
    def usable(self) -> bool:
        return self.outcome in ("judged", "ruled_out")


@dataclass
class World:
    """A frozen set, rebuilt into what the ranking's own functions take."""

    frozen: FrozenSet
    person: Person
    skills: frozenset[str]
    evidence: dict[int, tuple[str, list[RoleEvidence]]]
    stops: StopIndex | None
    # How each task is asked of the model, read once here: the cases run in threads that must
    # touch no database.
    specs: dict[str, Spec] = field(default_factory=dict)


def world_of(frozen: FrozenSet, stops: StopIndex | None) -> World:
    person = Person(
        user_id=0,
        hard=frozen.person.hard,
        soft=frozen.person.soft,
        home=Point(*frozen.person.home) if frozen.person.home else None,
        tracks=[
            TrackView(id=track.id, overrides=track.overrides, text="", text_hash="")
            for track in frozen.person.tracks
        ],
    )
    evidence = {
        track.id: (
            track.name,
            [
                RoleEvidence(
                    role.heading,
                    tuple(
                        EvidenceBullet(
                            bullet.id, bullet.text, bullet.evidence_level, tuple(bullet.skills)
                        )
                        for bullet in role.bullets
                    ),
                )
                for role in track.evidence
            ],
        )
        for track in frozen.person.tracks
    }
    specs = {task: spec_for(task) for task in ("extractor", "fit-judge")}
    return World(frozen, person, frozenset(frozen.person.skills), evidence, stops, specs)


def _posting(frozen: FrozenPosting) -> JobPosting:
    """The posting as the ranking's functions expect it. Never saved."""
    return JobPosting(
        id=frozen.id,
        source=frozen.source,
        title=frozen.title,
        company_name=frozen.company_name,
        description_text=frozen.description_text,
        content_hash=content_hash(frozen.description_text),
        location_text=frozen.location_text,
        locations=frozen.locations,
        city=frozen.city,
        workplace_type=frozen.workplace_type,
        employment_type=frozen.employment_type,
        salary_min=frozen.salary_min,
        salary_max=frozen.salary_max,
        salary_currency=frozen.salary_currency,
        salary_period=frozen.salary_period,
        salary_origin=frozen.salary_origin,
        ai_screening=frozen.ai_screening,
        first_seen_at=frozen.posted_at,
        last_seen_at=frozen.posted_at,
    )


def _key(quote: str) -> str:
    return " ".join(quote.lower().split())


def run_case(world: World, case: FrozenCase, variant: Variant) -> CaseRun:
    """One case through the ranking's own steps, asking the gateway and storing nothing."""
    frozen = world.frozen
    posting = _posting(case.posting)
    currency = frozen.person.default_currency
    office = Point(*case.posting.office) if case.posting.office else None
    calls: list[Call] = []

    def located(facts: PostingFacts) -> PostingFacts:
        # The office the catalog had on the day the set was frozen, as `with_office` gives it.
        facts.office = office if facts.workplace_type != "remote" else None
        return facts

    first, passing = filter_for(world.person, located(facts_of(posting, currency)))
    if first.rejections:
        return CaseRun(posting.pk, "ruled_out")
    track_id = case.track_id if case.track_id in world.evidence else None
    if track_id is None:
        track_id = next(iter(passing or world.evidence))
    track_name, track_evidence = world.evidence[track_id]

    read = ask(
        extracting.POSTING_EXTRACTION,
        extracting.model_input(posting),
        model=variant.models.get("extractor"),
        spec=world.specs.get("extractor"),
    )
    calls.append(_call("extractor", read))
    if read.outcome != CallOutcome.OK or not isinstance(read.output, extracting.Extracted):
        return CaseRun(posting.pk, str(read.outcome), calls=tuple(calls))
    reading = extracting.verify(read.output, posting)

    facts = located(facts_with(posting, reading, currency))
    second, _passing = filter_for(world.person, facts)
    if second.rejections:
        return CaseRun(posting.pk, "ruled_out", calls=tuple(calls))

    answer = ask(
        ModelTask(
            name="fit-judge",
            prompt_version=judging.PROMPT_VERSION,
            system=judging.rubric_with(track_evidence, track_name),
            output=judging.FitVerdict,
        ),
        judging.judge_input(posting, reading),
        model=variant.models.get("fit-judge"),
        spec=world.specs.get("fit-judge"),
    )
    calls.append(_call("fit-judge", answer))
    if answer.outcome != CallOutcome.OK or not isinstance(answer.output, judging.FitVerdict):
        return CaseRun(posting.pk, str(answer.outcome), calls=tuple(calls))

    verdicts = judging.check(answer.output, posting, reading, track_evidence)
    around = judging.Surroundings(
        now=frozen.frozen_at,
        posted_at=case.posting.posted_at,
        reposts=case.posting.reposts,
        company_tags=list(case.posting.company_tags),
        stops=world.stops,
        own_tags=list(case.posting.own_tags),
        focus=case.posting.focus,
    )
    scored = scoring.score(
        judging.scoring_context(
            world.person, posting, facts, reading, verdicts, world.skills, around
        )
    )
    by_id = {entry["requirement_id"]: entry["verdict"] for entry in verdicts["requirements"]}
    return CaseRun(
        posting.pk,
        "judged",
        score=scored.score,
        components=scored.components,
        verdicts={
            _key(requirement["quote"]): by_id.get(requirement["id"], "unknown")
            for requirement in reading["requirements"]
        },
        calls=tuple(calls),
    )


# One repeat of one variant: a run per case, in the set's order.
Repeat = list[CaseRun]


def _spread[RunT](
    count: int,
    repeats: int,
    workers: int,
    run: Callable[[int], RunT],
    first: RunT | None,
) -> list[list[RunT]]:
    """``run(case index)`` for every case, ``repeats`` times, a few at a time.

    ``first`` is the first case's first run when the caller has already made it, to see that
    the service answers before sending the rest. It takes its place and is not asked again.
    """
    jobs = [index for _repeat in range(repeats) for index in range(count)]
    waiting = jobs[1:] if first is not None else jobs
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        done = list(pool.map(run, waiting))
    if first is not None:
        done.insert(0, first)
    return [done[repeat * count : (repeat + 1) * count] for repeat in range(repeats)]


def run_variant(
    world: World,
    cases: list[FrozenCase],
    variant: Variant,
    repeats: int,
    workers: int,
    first: CaseRun | None = None,
) -> list[Repeat]:
    """Every case, ``repeats`` times. The calls go out a few at a time; no database is touched."""
    return _spread(
        len(cases), repeats, workers, lambda index: run_case(world, cases[index], variant), first
    )


# --- The numbers

# One case in one repeat, with the answer it was given.
Row = tuple[FrozenCase, CaseRun]
Metric = Callable[[list[Row]], float | None]


def system_verdict(run: CaseRun, quote: str) -> str | None:
    """The run's verdict on a labelled requirement, or None when the reading did not find it."""
    wanted = _key(quote)
    if wanted in run.verdicts:
        return run.verdicts[wanted]
    # The same requirement quoted a little longer or shorter.
    for found, verdict in run.verdicts.items():
        if wanted in found or found in wanted:
            return verdict
    return None


def _must_haves(rows: list[Row]) -> list[tuple[str, str]]:
    """(labelled, system) for each labelled must-have of a judged case that the reading found."""
    return [
        (label.verdict, verdict)
        for case, run in rows
        if run.outcome == "judged"
        for label in case.must_haves
        if (verdict := system_verdict(run, label.quote)) is not None
    ]


def precision_at(k: int) -> Metric:
    def metric(rows: list[Row]) -> float | None:
        shown = sorted(
            (row for row in rows if row[1].score is not None),
            key=lambda row: (-(row[1].score or 0.0), row[0].posting.id),
        )[:k]
        if not shown:
            return None
        return sum(case.fit >= RELEVANT_FROM for case, _run in shown) / len(shown)

    return metric


def _ranks(values: list[float]) -> list[float]:
    """Positions from 1, with tied values sharing the mean of the positions they take."""
    order = sorted(range(len(values)), key=lambda index: values[index])
    ranks = [0.0] * len(values)
    start = 0
    while start < len(order):
        end = start
        while end + 1 < len(order) and values[order[end + 1]] == values[order[start]]:
            end += 1
        for position in range(start, end + 1):
            ranks[order[position]] = (start + end) / 2 + 1
        start = end + 1
    return ranks


def rank_correlation(rows: list[Row]) -> float | None:
    """Spearman's, between the ranking's order and the labels. A posting ruled out stands
    below every posting that was scored."""
    if len(rows) < 3:
        return None
    system = _ranks([run.score if run.score is not None else -1.0 for _case, run in rows])
    labels = _ranks([float(case.fit) for case, _run in rows])
    mean_s, mean_l = sum(system) / len(rows), sum(labels) / len(rows)
    spread_s = math.sqrt(sum((value - mean_s) ** 2 for value in system))
    spread_l = math.sqrt(sum((value - mean_l) ** 2 for value in labels))
    if spread_s == 0 or spread_l == 0:
        return None
    shared = sum(
        (ours - mean_s) * (theirs - mean_l) for ours, theirs in zip(system, labels, strict=True)
    )
    return shared / (spread_s * spread_l)


def must_have_agreement(rows: list[Row]) -> float | None:
    pairs = _must_haves(rows)
    return sum(label == verdict for label, verdict in pairs) / len(pairs) if pairs else None


def over_claimed(rows: list[Row]) -> float | None:
    """How often a must-have was given more than the person gave it. The costly direction:
    what is called met may end up on a CV."""
    pairs = _must_haves(rows)
    if not pairs:
        return None
    return sum(
        VERDICT_RANK.get(verdict, -1) > VERDICT_RANK[label] for label, verdict in pairs
    ) / len(pairs)


def metrics_for(k: int) -> dict[str, Metric]:
    return {
        f"precision@{k}": precision_at(k),
        "rank correlation": rank_correlation,
        "must-have agreement": must_have_agreement,
        "over-claimed": over_claimed,
    }


LOWER_IS_BETTER = frozenset({"over-claimed", "not in the posting"})


def _mean(values: list[float | None]) -> float | None:
    known = [value for value in values if value is not None]
    return sum(known) / len(known) if known else None


def _over_repeats(
    repeats: Sequence[Sequence[Any | None]],
    metric: Callable[[list[Any]], float | None],
    picked: list[int],
) -> float | None:
    """The metric on the picked cases, in each repeat, averaged. A case that failed in a repeat
    is left out of that repeat."""
    return _mean(
        [
            metric([row for index in picked if (row := repeat[index]) is not None])
            for repeat in repeats
        ]
    )


def _interval(values: list[float]) -> tuple[float, float] | None:
    if not values:
        return None
    ordered = sorted(values)
    last = len(ordered) - 1
    return ordered[math.floor(0.025 * last)], ordered[math.ceil(0.975 * last)]


@dataclass
class Measured:
    value: float | None
    per_repeat: list[float | None]
    interval: tuple[float, float] | None
    # Against the baseline, over the same resampled cases. None for the baseline itself.
    difference: float | None = None
    difference_interval: tuple[float, float] | None = None


def measure(
    tables: Mapping[str, Sequence[Sequence[Any | None]]],
    metrics: Mapping[str, Callable[[list[Any]], float | None]],
    baseline: str,
    *,
    draws: int = 2000,
    seed: int = 0,
) -> dict[str, dict[str, Measured]]:
    """Each metric for each variant, with a 95% interval from resampling the cases.

    ``tables[variant][repeat][case]`` is the case's row, or None when it failed. Every variant
    is measured on the same resampled cases in each draw, which is what makes the interval of
    a difference narrower than the two intervals laid side by side: most of what moves a
    number from one draw to the next is which cases were drawn, and that is shared.
    """
    size = len(next(iter(tables.values()))[0])
    everything = list(range(size))
    # Seeded, so that the same run prints the same interval twice. Not a secret.
    rng = random.Random(seed)  # noqa: S311
    samples = [[rng.randrange(size) for _ in everything] for _ in range(draws)]
    result: dict[str, dict[str, Measured]] = {name: {} for name in tables}
    for label, metric in metrics.items():
        drawn = {
            name: [_over_repeats(repeats, metric, picked) for picked in samples]
            for name, repeats in tables.items()
        }
        for name, repeats in tables.items():
            measured = Measured(
                value=_over_repeats(repeats, metric, everything),
                per_repeat=[
                    metric([row for row in repeat if row is not None]) for repeat in repeats
                ],
                interval=_interval([value for value in drawn[name] if value is not None]),
            )
            if name != baseline:
                base = _over_repeats(tables[baseline], metric, everything)
                if measured.value is not None and base is not None:
                    measured.difference = measured.value - base
                measured.difference_interval = _interval(
                    [
                        mine - theirs
                        for mine, theirs in zip(drawn[name], drawn[baseline], strict=True)
                        if mine is not None and theirs is not None
                    ]
                )
            result[name][label] = measured
    return result


def undecided(measured: dict[str, Measured], max_drop: float) -> list[str]:
    """The metrics on which a drop larger than ``max_drop`` cannot be excluded.

    Empty means the candidate may replace the baseline. Anything else, including a metric that
    could not be computed at all, means the baseline stays (plan, 5.6).
    """
    open_questions = []
    for label, value in measured.items():
        interval = value.difference_interval
        if interval is None:
            open_questions.append(label)
        elif label in LOWER_IS_BETTER:
            if interval[1] >= max_drop:
                open_questions.append(label)
        elif interval[0] <= -max_drop:
            open_questions.append(label)
    return open_questions


def table_of(cases: list[FrozenCase], repeats: list[Repeat]) -> list[list[Row | None]]:
    return [
        [(case, run) if run.usable else None for case, run in zip(cases, repeat, strict=True)]
        for repeat in repeats
    ]


def good_ruled_out(cases: list[FrozenCase], repeat: Repeat) -> tuple[int, int]:
    """Of the postings the person rated 4 or 5, how many a filter ruled out, and how many
    there were."""
    good = [run for case, run in zip(cases, repeat, strict=True) if case.fit >= RELEVANT_FROM]
    return sum(run.outcome == "ruled_out" for run in good), len(good)


# --- The reading on its own: a small made-up set with the facts each posting states


class ExpectedFacts(Strict):
    """What a careful reader finds in the posting. Requirements by the posting's words."""

    must: list[str] = []
    nice: list[str] = []
    years_required: float | None = None
    years_max: float | None = None
    seniority: str = "unknown"
    languages: list[str] = []
    onsite_days_per_week: float | None = None
    salary: tuple[float, float] | None = None
    ai_screening: str = "unknown"
    existing_vacancy: str = "unknown"


class ReadingCase(Strict):
    id: str
    title: str
    text: str
    expected: ExpectedFacts


class ReadingSet(Strict):
    format: Literal[1] = 1
    name: str = pydantic.Field(min_length=1, max_length=60)
    synthetic: bool = False
    cases: list[ReadingCase] = pydantic.Field(min_length=1)


@dataclass(frozen=True)
class Reading:
    case_id: str
    outcome: str
    data: dict[str, Any] | None = None
    calls: tuple[Call, ...] = ()

    @property
    def usable(self) -> bool:
        return self.data is not None


def read_case(case: ReadingCase, variant: Variant, spec: Spec | None = None) -> Reading:
    """One posting through the app's own reading and its checks in code. Nothing is stored.
    ``spec`` is read beforehand when this runs in a thread, which must touch no database."""
    posting = JobPosting(title=case.title, description_text=case.text)
    result = ask(
        extracting.POSTING_EXTRACTION,
        extracting.model_input(posting),
        model=variant.models.get("extractor"),
        spec=spec,
    )
    calls = (_call("extractor", result),)
    if result.outcome != CallOutcome.OK or not isinstance(result.output, extracting.Extracted):
        return Reading(case.id, str(result.outcome), calls=calls)
    return Reading(case.id, "read", extracting.verify(result.output, posting), calls)


def read_variant(
    cases: list[ReadingCase],
    variant: Variant,
    repeats: int,
    workers: int,
    first: Reading | None = None,
) -> list[list[Reading]]:
    spec = spec_for("extractor")
    return _spread(
        len(cases), repeats, workers, lambda index: read_case(cases[index], variant, spec), first
    )


ReadingRow = tuple[ReadingCase, Reading]


def _facts_right(case: ReadingCase, data: dict[str, Any]) -> float:
    expected = case.expected
    salary = (
        (data["salary_min"], data["salary_max"])
        if data["salary_min"] is not None or data["salary_max"] is not None
        else None
    )
    right = [
        data["years_required"] == expected.years_required,
        # A reading made before the limit was asked for has none.
        data.get("years_max") == expected.years_max,
        data["seniority"] == expected.seniority,
        set(data["languages"]) == set(expected.languages),
        data["onsite_days_per_week"] == expected.onsite_days_per_week,
        salary == expected.salary,
        data["ai_screening"] == expected.ai_screening,
        data["existing_vacancy"] == expected.existing_vacancy,
    ]
    return sum(bool(item) for item in right) / len(right)


def facts_right(rows: list[ReadingRow]) -> float | None:
    """Of the eight stated facts, the share read as a careful reader would."""
    return _mean([_facts_right(case, run.data) for case, run in rows if run.data is not None])


def requirements_found(rows: list[ReadingRow]) -> float | None:
    """Of the requirements a careful reader lists, the share found, with the right weight."""
    found, wanted = 0, 0
    for case, run in rows:
        if run.data is None:
            continue
        read = {
            _key(requirement["quote"]): requirement["importance"]
            for requirement in run.data["requirements"]
        }
        for importance, quotes in (("must", case.expected.must), ("nice", case.expected.nice)):
            for quote in quotes:
                wanted += 1
                key = _key(quote)
                found += any(
                    importance == given and (key in words or words in key)
                    for words, given in read.items()
                )
    return found / wanted if wanted else None


def not_in_the_posting(rows: list[ReadingRow]) -> float | None:
    """The share of readings where code had to drop something whose quote was not there."""
    return _mean([float(bool(run.data["issues"])) for _case, run in rows if run.data is not None])


READING_METRICS: dict[str, Callable[[list[Any]], float | None]] = {
    "facts right": facts_right,
    "requirements found": requirements_found,
    "not in the posting": not_in_the_posting,
}
