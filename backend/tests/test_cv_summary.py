"""A tailored CV's summary and skills line: what code lets stand of what the writer proposes.

The summary is held sentence by sentence to the bullets each names and to the person's own words
above the experience; the skills line to the skills the bullets are tagged with. No database:
the checks are plain functions over what a build froze.
"""

from __future__ import annotations

from apps.cv import building
from apps.cv.claims import Source
from apps.cv.details import Details
from apps.cv.models import CvBuild, CvLine
from apps.cv.rewriting import OwnWords, SummarySentence, check_summary, picked_skills

ROLES = ["Analyst Example Retail Ltd", "Intern Placeholder Bank"]
GIVEN = {
    1: Source(
        id=1,
        role_id=10,
        text="Wrote the monthly margin report in SQL for 40 store managers",
        evidence_level="hands_on",
        skills=("SQL", "Excel"),
        metrics=("40 store managers",),
        role_words=ROLES[0],
    ),
    2: Source(
        id=2,
        role_id=10,
        text="Supervised the contractor who built the Power BI dashboards",
        evidence_level="supervised",
        skills=("Power BI",),
        role_words=ROLES[0],
    ),
    3: Source(
        id=3,
        role_id=20,
        text="Led the move of the branch reports to a shared drive",
        evidence_level="led",
        role_words=ROLES[1],
    ),
}
VOCABULARY = ["SQL", "Excel", "Power BI", "Looker", "Python"]
OWN = OwnWords(
    headline="Data analyst",
    summary="Analyst with six years of retail reporting. Built my first dashboards in Excel.",
    languages=("English (native)", "French (B2)"),
)


def _check(*sentences: tuple[str, list[int]], own: OwnWords = OWN) -> tuple[str, ...]:
    return check_summary(
        [SummarySentence(text, tuple(ids)) for text, ids in sentences],
        GIVEN,
        own,
        language="en-CA",
        vocabulary=VOCABULARY,
        role_words=ROLES,
    )


def test_the_persons_own_summary_returned_as_it_was_stands():
    # A false alarm on the person's own words would refuse what they wrote themselves.
    assert (
        _check(
            ("Analyst with six years of retail reporting.", []),
            ("Built my first dashboards in Excel.", []),
        )
        == ()
    )


def test_a_sentence_may_rest_on_bullets_of_several_roles():
    assert (
        _check(
            (
                "Analyst who wrote the monthly margin report in SQL for 40 store managers and "
                "supervised the Power BI dashboards.",
                [1, 2],
            ),
            ("Bilingual in English and French, with roles at Example Retail Ltd.", []),
        )
        == ()
    )


def test_numbers_names_and_skills_must_come_from_its_sources():
    assert _check(("Analyst with eight years of retail reporting.", [])) == (
        "number_not_in_sources",
    )
    assert _check(("Analyst who reported for Acme Stores.", [1])) == ("name_not_in_sources",)
    # Looker is what the posting asks for; no source says it.
    assert _check(("Analyst who wrote reports in SQL and Looker.", [1])) == (
        "name_not_in_sources",
        "skill_not_on_sources",
    )
    # A skill on a bullet the sentence does not name is not its to claim.
    assert _check(("Analyst at home in Power BI.", [1])) == (
        "name_not_in_sources",
        "skill_not_on_sources",
    )


def test_an_opening_verb_is_held_to_the_lowest_level_of_its_bullets():
    # The supervised bullet says the contractor built them: the sentence says the person did.
    assert _check(("Built the Power BI dashboards.", [2])) == ("verb_claims_more",)
    assert _check(("Led the move of the branch reports.", [3])) == ()
    assert _check(("Led the move of the branch reports and the dashboards.", [2, 3])) == (
        "verb_claims_more",
    )
    # Resting on the person's words alone: a verb they use is theirs, another one is not.
    assert _check(("Built dashboards in Excel.", [])) == ()
    assert _check(("Designed dashboards in Excel.", [])) == ("verb_claims_more",)
    # A noun phrase claims nothing by its first word.
    assert _check(("Analyst who supervised the Power BI dashboards.", [2])) == ()


def test_a_strong_verb_further_in_is_held_to_the_level_too():
    assert _check(("Analyst who built the Power BI dashboards.", [2])) == ()  # its bullet says it
    assert _check(("Analyst who developed the Power BI dashboards.", [2])) == ("verb_claims_more",)


def test_a_sentence_must_rest_on_something():
    assert _check(("Analyst who reviewed the report.", [99])) == ("unknown_source",)
    assert _check(("Analyst who cares about data.", []), own=OwnWords()) == ("no_source",)
    assert _check(("Analyst who wrote the monthly margin report.", [1]), own=OwnWords()) == ()


def test_a_summary_has_a_length():
    sentence = ("Analyst with six years of retail reporting.", [])
    assert _check(*[sentence] * 7) == ("too_long",)
    assert check_summary(
        [], GIVEN, OWN, language="en-CA", vocabulary=VOCABULARY, role_words=ROLES
    ) == ("empty",)


def test_own_words_are_read_as_one_paragraph():
    own = OwnWords.of(
        {"headline": " Data  analyst ", "summary": "Line one\nline two", "languages": ["", "Fr"]}
    )
    assert own == OwnWords("Data analyst", "Line one line two", ("Fr",))
    assert own.shown() == "Headline: Data analyst\nSummary: Line one line two\nLanguages: Fr"
    assert OwnWords().shown() == ""


def test_a_saved_summary_loses_the_line_breaks_pasted_into_it():
    details = Details.model_validate({"summary": "Analyst who writes\n reports.\n\nIn SQL."})
    assert details.summary == "Analyst who writes reports. In SQL."


def test_the_writers_skills_are_kept_to_the_tagged_ones_in_its_order():
    tagged = ["Excel", "Power BI", "SQL"]
    assert picked_skills(["sql", "Looker", "Power BI", "SQL", " excel "], tagged) == [
        "SQL",
        "Power BI",
        "Excel",
    ]
    many = [f"Skill {index}" for index in range(20)]
    assert len(picked_skills(many, many)) == 12


def _line(skills: list[str], requirement_ids: list[str] = ()) -> CvLine:
    return CvLine(
        role_id=10,
        sources=[{"id": 1, "text": "", "evidence_level": "hands_on", "skills": skills}],
        requirement_ids=list(requirement_ids),
    )


def test_code_ranks_the_skills_when_the_writer_picked_none():
    build = CvBuild(stack=["Power BI"])
    lines = [
        _line(["Excel", "Accounting"]),
        _line(["Excel", "Python"], ["r2"]),
        _line(["SQL", "Power BI"]),
        _line(["Payroll"]),
        _line(["Payroll"]),
    ]
    requirements = [
        {"id": "r1", "quote": "Strong SQL", "importance": "nice"},
        {"id": "r2", "quote": "Reporting for finance", "importance": "must"},
        {"id": "r3", "quote": "Advanced Excel", "importance": "must"},
    ]
    # The posting's tools; a must-have's words; a nice-to-have's; a must-have's lines; the rest,
    # the most used first.
    assert building.ranked_skills(build, lines, requirements) == [
        "Power BI",
        "Excel",
        "SQL",
        "Python",
        "Payroll",
        "Accounting",
    ]
