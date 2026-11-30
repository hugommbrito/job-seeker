"""Rule 5 in code: whether a rewritten CV line may stand on the bullets it names.

Every test here gives the check a line a model might plausibly write, and the sources it was
written from. None of them asks the model anything: the point is that the decision is code's.
"""

from __future__ import annotations

import pytest

from apps.cv.claims import (
    LEVELS,
    Source,
    allowed_verbs,
    check_line,
    lowest_level,
    numbers_in,
)

HANDS_ON = Source(
    1,
    role_id=10,
    text="Built the payments reconciliation service in Python, matching 2 million records a day",
    evidence_level="hands_on",
    skills=("Python", "PostgreSQL"),
    metrics=("2 million records a day",),
    role_words="Software Engineer Example Payments Inc.",
)
SUPERVISED = Source(
    2,
    role_id=10,
    text="Supervised two contractors who migrated the reporting database to PostgreSQL",
    evidence_level="supervised",
    skills=("PostgreSQL",),
    role_words="Software Engineer Example Payments Inc.",
)
LED = Source(
    3,
    role_id=10,
    text="Led a team of five through the rewrite of the onboarding flow, cutting drop-off by 30%",
    evidence_level="led",
    skills=("React",),
    metrics=("30%", "team of five"),
    role_words="Software Engineer Example Payments Inc.",
)
OTHER_ROLE = Source(
    4,
    role_id=11,
    text="Wrote the monthly margin report in SQL",
    evidence_level="hands_on",
    skills=("SQL",),
    role_words="Analyst Example Retail Ltd",
)
GIVEN = {source.id: source for source in (HANDS_ON, SUPERVISED, LED, OTHER_ROLE)}
VOCABULARY = ["Python", "PostgreSQL", "React", "SQL", "Kubernetes", "machine learning", "Go"]


def check(text, *ids, language="en-CA"):
    return check_line(text, ids, GIVEN, language=language, vocabulary=VOCABULARY)


# --- What stands


def test_a_faithful_rewrite_stands_at_its_sources_level():
    verdict = check(
        "Built a Python reconciliation service matching 2 million payment records a day", 1
    )
    assert verdict.problems == ()
    assert verdict.level == "hands_on"
    assert verdict.may_stand


def test_a_merged_line_inherits_the_lowest_level_of_its_sources():
    verdict = check(
        "Supervised two contractors migrating reporting to PostgreSQL, alongside the "
        "reconciliation service of 2 million records a day",
        1,
        2,
    )
    assert verdict.level == "supervised"
    assert verdict.problems == ()


def test_the_levels_are_ordered_from_least_claimed():
    assert LEVELS == ("supervised", "led", "hands_on")
    assert lowest_level(["hands_on", "led"]) == "led"
    assert lowest_level(["hands_on", "supervised", "led"]) == "supervised"
    with pytest.raises(ValueError, match="no evidence level"):
        lowest_level([])


# --- Sources


def test_a_line_must_name_bullets_it_was_given():
    assert check("Built the service", 99).problems == ("unknown_source",)
    assert check("Built the service").problems == ("unknown_source",)
    assert check("Built the service", 1, 1).problems == ("unknown_source",)
    assert check("Built the service", 1, 99).level is None


def test_a_line_may_not_merge_two_roles():
    assert check("Built the service and wrote the report in SQL", 1, 4).problems == ("mixed_roles",)


# --- Verbs


@pytest.mark.parametrize(
    "text",
    [
        "Built the migration of the reporting database to PostgreSQL",
        "Migrated the reporting database to PostgreSQL with two contractors",
        "Led two contractors through the PostgreSQL migration",
    ],
)
def test_supervised_work_cannot_open_with_a_verb_that_claims_more(text):
    assert "verb_claims_more" in check(text, 2).problems


def test_supervised_work_cannot_claim_more_further_in_the_line_either():
    verdict = check("Oversaw two contractors and built the PostgreSQL migration", 2)
    assert "verb_claims_more" in verdict.problems


def test_a_strong_verb_the_sources_use_for_someone_else_may_stay():
    # Found by the evaluation: refusing this would refuse the person's own words.
    source = Source(
        7, 10, "Supervised the contractor who built the Power BI dashboards", "supervised",
        skills=("Power BI",),
    )  # fmt: skip
    given = {7: source}

    def verdict(text):
        return check_line(text, [7], given, language="en-CA", vocabulary=["Power BI"])

    assert verdict("Supervised the contractor who built our Power BI dashboards").problems == ()
    assert verdict("Built the Power BI dashboards").problems == ("verb_claims_more",)
    assert verdict("Oversaw the Power BI dashboards and designed them").problems == (
        "verb_claims_more",
    )


def test_led_work_may_say_led_but_not_built():
    assert check("Led a team of five through the onboarding rewrite", 3).problems == ()
    assert "verb_claims_more" in check("Built the onboarding flow with a team of five", 3).problems


def test_a_lower_levels_verb_is_always_allowed():
    assert check("Reviewed the reconciliation service of 2 million records a day", 1).problems == ()


def test_a_line_must_open_with_a_verb_from_the_list():
    assert check("Successfully built the reconciliation service in Python", 1).problems == (
        "verb_not_allowed",
    )
    assert check("Responsible for reconciliation in Python", 1).problems == ("verb_not_allowed",)


def test_an_adjective_that_looks_like_a_verb_is_not_a_claim():
    # "migrated" after the first word is not one of the strong verbs: data can be migrated.
    assert check("Supervised two contractors on the migrated PostgreSQL database", 2).problems == ()


def test_french_lines_use_the_french_lists():
    assert (
        check(
            "Supervisé deux contractuels lors de la migration vers PostgreSQL", 2, language="fr-CA"
        ).problems
        == ()
    )
    assert (
        "verb_claims_more"
        in check("Conçu la migration de la base vers PostgreSQL", 2, language="fr-CA").problems
    )
    assert (
        "verb_claims_more"
        in check(
            "Supervisé deux contractuels et développé la migration vers PostgreSQL",
            2,
            language="fr-CA",
        ).problems
    )
    # Accents and capitals do not matter.
    assert "elabore" in allowed_verbs("hands_on", "fr-CA")
    assert "elabore" not in allowed_verbs("led", "fr-CA")


def test_an_english_verb_is_not_accepted_in_a_french_line():
    assert check("Built the service in Python", 1, language="fr-CA").problems == (
        "verb_not_allowed",
    )


# --- Numbers


@pytest.mark.parametrize(
    "text",
    [
        "Built a Python reconciliation service matching 3 million records a day",
        "Built a Python reconciliation service matching 2 million records a day for 40 clients",
        "Built a Python reconciliation service, cutting errors by 50%",
        "Built a Python reconciliation service in 2021",
    ],
)
def test_a_number_the_sources_do_not_state_is_refused(text):
    assert "number_not_in_sources" in check(text, 1).problems


def test_a_number_may_be_written_in_words_or_figures():
    assert check("Supervised 2 contractors migrating reporting to PostgreSQL", 2).problems == ()
    assert (
        check("Led a team of 5 through the onboarding rewrite, cutting drop-off by 30%", 3).problems
        == ()
    )
    assert (
        "number_not_in_sources"
        in check("Supervised three contractors migrating reporting to PostgreSQL", 2).problems
    )


def test_numbers_are_read_as_written_in_either_language():
    assert numbers_in("1,200 users and 1 200 utilisateurs") == {numbers_in("1200").pop()}
    assert numbers_in("a 1.5x speed-up") == numbers_in("un gain de 1,5x")
    assert numbers_in("2021 2022") == {numbers_in("2021").pop(), numbers_in("2022").pop()}
    assert numbers_in("a dozen reports, half the time") == numbers_in("12 and 0.5")


# --- Names


@pytest.mark.parametrize(
    "text",
    [
        "Built the reconciliation service in Python for Example Bank",
        "Built the reconciliation service in Python on AWS",
        "Built the reconciliation service in Python with GPT-4",
    ],
)
def test_a_name_the_sources_do_not_give_is_refused(text):
    assert "name_not_in_sources" in check(text, 1).problems


def test_the_roles_own_employer_and_title_may_be_named():
    verdict = check(
        "Built Example Payments' Python reconciliation service, 2 million records a day", 1
    )
    assert "name_not_in_sources" not in verdict.problems


def test_a_name_is_matched_as_a_whole_word():
    # "API" is not found inside "rapid".
    source = Source(9, 12, "Wrote rapid prototypes", "hands_on")
    verdict = check_line(
        "Wrote rapid API prototypes", [9], {9: source}, language="en-CA", vocabulary=[]
    )
    assert verdict.problems == ("name_not_in_sources",)


# --- Vocabulary


def test_a_skill_from_the_posting_cannot_be_added_to_a_bullet_not_tagged_with_it():
    verdict = check("Built the reconciliation service in Python on kubernetes", 1)
    assert "skill_not_on_sources" in verdict.problems
    verdict = check(
        "Built a machine learning reconciliation service in Python, 2 million records a day", 1
    )
    assert verdict.problems == ("skill_not_on_sources",)


def test_a_skill_tagged_on_a_source_may_be_named_though_its_text_does_not():
    verdict = check(
        "Built the reconciliation service in Python on PostgreSQL, 2 million records a day", 1
    )
    assert verdict.problems == ()


def test_a_short_skill_name_is_matched_with_its_capitals():
    # "Go" is a language; "go-to" is not a claim of using it.
    verdict = check("Built the go-to reconciliation service in Python, 2 million records a day", 1)
    assert verdict.problems == ()


# --- Shape


def test_an_empty_or_overlong_line_is_refused():
    assert check("   ", 1).problems == ("empty",)
    assert "too_long" in check("Built " + "the service " * 40, 1).problems


def test_a_bullet_mark_the_model_added_is_ignored():
    assert (
        check("• Built the reconciliation service in Python, 2 million records a day", 1).problems
        == ()
    )
