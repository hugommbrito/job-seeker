"""Laying a CV out as a PDF, and the checks every PDF has to pass.

Most of these run anywhere, with a renderer that only counts. The ones marked as needing the
real renderer run where WeasyPrint's libraries are installed: in CI, and in the image through
`manage.py check_cv_pdf` (`make pdf-check`). Without them they are skipped and say why.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from apps.cv import canadian, pdf
from apps.cv.document import Bullet, CvDocument, Entry, Header, Section, month_year, period
from apps.cv.pdf import PdfFacts, compare_text, drop_order, fit, normalised, render_html
from apps.cv.sample import sample

TEMPLATE = Path(pdf.__file__).parent / "templates" / "cv" / "document.html"

needs_renderer = pytest.mark.skipif(
    not pdf.available(), reason="WeasyPrint's libraries (Pango) are not installed here"
)


def _cv(bullets: int = 3, **header) -> CvDocument:
    return CvDocument(
        header=Header(name="Sam Placeholder", **header),
        sections=[
            Section(
                kind="experience",
                entries=[
                    Entry(
                        title="Analyst",
                        organisation="Example Corp",
                        period="2021 – 2023",
                        bullets=[
                            Bullet(
                                text=f"Did thing number {index}", priority=index, key=f"b{index}"
                            )
                            for index in range(bullets)
                        ],
                    )
                ],
            )
        ],
    )


class CountingRenderer:
    """Pretends a page holds ``per_page`` bullets, and makes a "PDF" of the visible text."""

    def __init__(self, per_page: int) -> None:
        self.per_page = per_page
        self.calls = 0

    def pages(self, html: str) -> int:
        self.calls += 1
        bullets = html.count("<li>")
        return max(1, -(-bullets // self.per_page))

    def pdf(self, html: str) -> bytes:
        return pdf.visible_text(html).encode()


def _reader(fonts: tuple[str, ...] = ("Carlito",), per_page: int = 10, garble: bool = False):
    def read(data: bytes) -> PdfFacts:
        text = data.decode()
        if garble:
            text = text.replace("thing", "th ing")
        bullets = text.count("•")
        return PdfFacts(max(1, -(-bullets // per_page)), text, fonts, 0)

    return read


# --- The words of the CV


def test_dates_keep_the_precision_they_were_given():
    assert month_year("2021", "en-CA") == "2021"
    assert month_year("2021-03", "en-CA") == "Mar 2021"
    assert month_year("2021-08", "fr-CA") == "août 2021"
    assert period("2021-03", "", True, "en-CA") == "Mar 2021 – Present"
    assert period("2021-03", "", True, "fr-CA") == "mars 2021 – aujourd’hui"
    assert period("2019", "2019", False, "en-CA") == "2019"
    assert period("", "2020-01", False, "en-CA") == "Jan 2020"


def test_the_headings_follow_the_language():
    assert ">Experience<" in render_html(_cv())
    french = _cv().model_copy(update={"language": "fr-CA"})
    html = render_html(french)
    assert ">Expérience professionnelle<" in html
    assert '<html lang="fr-CA">' in html


def test_each_language_is_a_bullet_of_its_own():
    # A language carries a level, often a test and its scores: joined by commas on one line they
    # run together. A comma inside one, which the API allows, stays within its bullet.
    cv = _cv(bullets=0).model_copy(
        update={"languages": ["Portuguese – Native", "French – B2, TCF"]}
    )
    text = normalised(pdf.visible_text(render_html(cv)))
    assert text.endswith(normalised("Languages • Portuguese – Native • French – B2, TCF"))


def test_text_from_the_person_is_escaped():
    cv = _cv()
    cv.sections[0].entries[0].bullets[0].text = '<img src="https://evil.example/x"> & more'
    html = render_html(cv)
    assert "<img" not in html
    assert "&lt;img" in html


def test_the_template_keeps_its_own_rules():
    # What the template's comment promises, held: each of these would put text on the page
    # that is not in the document, reorder it, or fetch something.
    template = TEMPLATE.read_text()
    css = template.split("<style>", 1)[1].split("</style>", 1)[0]
    for forbidden in ("content:", "text-transform", "letter-spacing", "float:", "url(", "columns"):
        assert forbidden not in css, forbidden
    assert "font-variant-ligatures: none" in css
    markup = template.split("{% endcomment %}", 1)[1]
    for forbidden in ("<img", "<svg", "<picture", "<link", "<script", "src="):
        assert forbidden not in markup, forbidden


def test_visible_text_reads_blocks_apart_and_skips_the_head():
    html = render_html(_cv(bullets=2, headline="Data person"))
    text = normalised(pdf.visible_text(html))
    assert text.startswith(
        normalised("Sam Placeholder Data person Experience Analyst — Example Corp")
    )
    assert "• Did thing number 0 • Did thing number 1" in text
    assert "Carlito" not in text  # the style sheet is not text


def test_normalising_ignores_spacing_and_ligatures_only():
    assert normalised("a  \n b\u00a0c") == "a b c"
    assert normalised("ﬁle") == "file"
    assert normalised("Engineer , Example") == "Engineer, Example"
    assert normalised("Engineer, Example") != normalised("Engineer, Exampel")


def test_a_line_that_wraps_after_a_hyphen_or_a_slash_still_matches():
    # The extractor reads the line end after "full-" or "CI/" as a space.
    assert compare_text("a full-stack app on CI/CD", "a full-\nstack app on CI/\nCD").matches
    assert compare_text("Toronto – remote", "Toronto –\nremote").matches
    assert not compare_text("a full-stack app", "a full-stack ap p").matches


def test_a_difference_in_the_text_layer_is_located():
    check = compare_text("Built the pipeline in Python", "Built the pipeline in Pyth0n")
    assert not check.matches
    assert "Python" in check.expected_near
    assert "Pyth0n" in check.found_near


# --- The page limit


def test_bullets_go_highest_priority_number_first_then_lowest_on_the_page():
    cv = _cv(bullets=4)
    cv.sections[0].entries[0].bullets[1].priority = 9
    cv.sections[0].entries[0].bullets[3].priority = 9
    assert drop_order(cv) == ["b3", "b1", "b2", "b0"]


def test_a_cv_that_fits_drops_nothing():
    result = fit(_cv(bullets=5), CountingRenderer(per_page=10), reader=_reader())
    assert result.pages == 1
    assert result.dropped == []
    assert result.problems == []


def test_the_fewest_bullets_are_dropped_to_fit_two_pages():
    renderer = CountingRenderer(per_page=10)
    result = fit(_cv(bullets=27), renderer, reader=_reader())
    assert result.pages == 2
    assert result.dropped == [f"b{index}" for index in range(26, 19, -1)]
    assert len(result.cv.bullets()) == 20
    # Found by halving, not one layout per bullet.
    assert renderer.calls < 10


def test_a_cv_too_long_even_without_bullets_keeps_them_and_says_so():
    class AlwaysLong(CountingRenderer):
        def pages(self, html: str) -> int:
            return 3

    result = fit(_cv(bullets=4), AlwaysLong(per_page=1), reader=lambda data: PdfFacts(3, "", (), 0))
    assert result.dropped == []
    assert "too_long" in result.problems


def test_a_role_left_without_bullets_stays_on_the_cv():
    shorter = _cv(bullets=2).without({"b0", "b1"})
    assert shorter.sections[0].entries[0].title == "Analyst"
    assert shorter.bullets() == []


def test_every_bullet_needs_a_key_to_be_dropped_by():
    cv = _cv(bullets=2)
    cv.sections[0].entries[0].bullets[1].key = ""
    with pytest.raises(ValueError, match="key"):
        fit(cv, CountingRenderer(per_page=10), reader=_reader())


def test_a_text_layer_that_differs_or_a_missing_font_stops_the_pdf():
    garbled = fit(_cv(), CountingRenderer(per_page=10), reader=_reader(garble=True))
    assert garbled.problems == ["text_layer_mismatch"]
    stand_in = fit(_cv(), CountingRenderer(per_page=10), reader=_reader(fonts=("DejaVuSans",)))
    assert stand_in.problems == ["font_missing"]


# --- The Canadian format


def test_a_header_without_personal_details_passes():
    assert canadian.problems(sample("en-CA")) == []
    assert canadian.problems(sample("fr-CA")) == []


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("headline", "Engineer, born on 1990-01-01", "date_of_birth"),
        ("location", "Toronto · Date of birth: 1990", "date_of_birth"),
        ("headline", "Analyst, 34 years old", "age"),
        ("headline", "Âge : 34", "age"),
        ("location", "Married, two children", "marital_status"),
        ("headline", "Analyste, célibataire", "marital_status"),
        ("headline", "SIN: 123 456 789", "social_insurance_number"),
        ("headline", "Headshot attached", "photo"),
    ],
)
def test_personal_details_in_the_header_are_named(field, value, reason):
    cv = _cv(**{field: value})
    assert reason in canadian.problems(cv)


def test_the_summary_is_read_and_the_bullets_are_not():
    cv = _cv()
    cv.sections[0].entries[0].bullets[0].text = "A tool born out of a hackathon"
    assert canadian.problems(cv) == []
    cv.summary = "Married to the craft"
    assert canadian.problems(cv) == ["marital_status"]


def test_the_document_has_no_field_for_a_photo_or_a_birth_date():
    fields = set(CvDocument.model_fields) | set(Header.model_fields)
    personal = re.compile(r"photo\w*|picture|\w*birth\w*|age|marital\w*|sin|gender")
    assert not {name for name in fields if personal.fullmatch(name)}


# --- The real renderer


@needs_renderer
@pytest.mark.parametrize("language", ["en-CA", "fr-CA"])
def test_the_sample_is_laid_out_in_two_pages_with_a_matching_text_layer(language):
    cv = sample(language)
    result = fit(cv, pdf.WeasyRenderer())
    assert result.pages <= 2
    assert result.dropped, "the sample is written to overflow"
    assert result.text.matches, (result.text.expected_near, result.text.found_near)
    assert result.problems == []
    assert any(font.startswith("Carlito") for font in result.fonts)


@needs_renderer
def test_a_bullet_that_wraps_at_a_hyphen_or_a_slash_reads_back_as_printed():
    # Padding moves the line end across the hyphenated and slashed words, so that some layout
    # ends a line right after a "-" or a "/", where Pango breaks with no space.
    cv = _cv(bullets=1)
    bullet = cv.sections[0].entries[0].bullets[0]
    renderer = pdf.WeasyRenderer()
    for padding in range(0, 40, 3):
        bullet.text = (
            "Built a service the whole company used, "
            + "x" * padding
            + " cross-functional end-to-end full-stack event-driven CI/CD client/server work"
        )
        result = fit(cv, renderer)
        assert result.text.matches, (padding, result.text.expected_near, result.text.found_near)


@needs_renderer
def test_the_renderer_refuses_to_fetch_anything():
    html = render_html(_cv()).replace("</head>", '<link rel="stylesheet" href="file:///etc/x">')
    with pytest.raises(pdf.RenderError):
        pdf.WeasyRenderer().pdf(html)
