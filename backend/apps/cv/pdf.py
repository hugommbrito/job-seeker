"""From a CV document to a checked PDF: the layout, the page limit and the text layer.

The PDF is made by WeasyPrint from a Django template, auto-escaped, with no JavaScript, and with
a URL fetcher that refuses everything: the template needs no outside file (its styles are
inline and its fonts are the image's own), so a request for one is a mistake to stop on, not
something to fetch.

Two checks hold every PDF made here, and neither trusts the renderer's own account:

- **At most two pages.** Counted by reading the finished file. When the CV runs longer,
  bullets are dropped in the fixed order their priorities give (``fit``), and the ones dropped
  are named, never lost in silence.
- **The text layer says what the page shows.** An applicant-tracking system reads the text
  layer, not the picture. The text read back from the PDF must equal the document's visible
  text once whitespace is normalised; a font without a glyph, a ligature or a reordered block
  would show up here as a difference.

WeasyPrint loads Pango when it is imported, so it is imported only when a PDF is made: the API
and the test suite run without the library, and only the worker renders.
"""

from __future__ import annotations

import io
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any, Protocol

from django.template.loader import render_to_string

from apps.cv.document import HEADINGS, CvDocument

MAX_PAGES = 2
# The family the template asks for. The image installs it; the check below says whether it was
# the one used.
FONT_FAMILY = "Carlito"


class RenderError(RuntimeError):
    """The renderer could not make a PDF: its libraries are missing, or the template asked for
    something it may not have."""


# --- The HTML


def render_html(cv: CvDocument) -> str:
    headings = HEADINGS[cv.language]
    contact = [
        value
        for value in (cv.header.location, cv.header.email, cv.header.phone, *cv.header.links)
        if value
    ]
    sections = [
        {
            "heading": headings[section.kind],
            "entries": [
                {
                    "title": entry.title,
                    "organisation": entry.organisation,
                    "when": " · ".join(part for part in (entry.period, entry.location) if part),
                    "bullets": entry.bullets,
                }
                for entry in section.entries
            ],
        }
        for section in cv.sections
        if section.entries
    ]
    return render_to_string(
        "cv/document.html",
        {"cv": cv, "headings": headings, "contact": contact, "sections": sections},
    )


# Elements that start a new line on the page, so that two blocks' words are not run together
# when the visible text is collected.
_BLOCKS = frozenset(
    {"p", "li", "ul", "ol", "h1", "h2", "h3", "div", "section", "header", "br", "body"}
)


class _VisibleText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._hidden = 0
        self._in_body = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("style", "script", "title", "head"):
            self._hidden += 1
        if tag == "body":
            self._in_body = True
        if tag in _BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("style", "script", "title", "head"):
            self._hidden = max(0, self._hidden - 1)
        if tag in _BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_body and not self._hidden:
            self.parts.append(data)


def visible_text(html: str) -> str:
    """The words the HTML puts on the page, in reading order."""
    parser = _VisibleText()
    parser.feed(html)
    parser.close()
    return "".join(parser.parts)


_SPACE = re.compile(r"\s+")
# A space that a text extractor may put before punctuation where a line changes font.
_SPACE_BEFORE_PUNCTUATION = re.compile(r" (?=[,.;:!?)\]])")
# A line may end right after a hyphen, a dash or a slash with no space there ("full-" then
# "stack", "CI/" then "CD"), and the extractor reads that line end as a space. Removing a
# space after these characters on both sides lets such a wrap match; it gives up catching a
# space wrongly added or lost after one of them, which changes no character an ATS reads.
_SPACE_AFTER_BREAK = re.compile(r"(?<=[-‐‒–—/|…]) ")


def normalised(text: str) -> str:
    """Text reduced to what the comparison is about: the characters, not the spacing."""
    text = unicodedata.normalize("NFKC", text).replace("­", "")
    text = _SPACE.sub(" ", text).strip()
    text = _SPACE_AFTER_BREAK.sub("", text)
    return _SPACE_BEFORE_PUNCTUATION.sub("", text)


# --- The renderer


class Renderer(Protocol):
    def pages(self, html: str) -> int: ...

    def pdf(self, html: str) -> bytes: ...


def _refuse(url: str, headers: Any = None) -> Any:
    raise RenderError("the CV template asked for an outside resource")


class WeasyRenderer:
    """The real renderer. Only the worker's image has the libraries it needs."""

    def __init__(self) -> None:
        try:
            import weasyprint  # loads Pango: see the module docstring
            from weasyprint.urls import URLFetcher
        except OSError as error:
            raise RenderError("the PDF renderer's libraries are not installed") from error

        class RefuseEverything(URLFetcher):  # type: ignore[misc]
            def fetch(self, url: str, headers: Any = None) -> Any:
                return _refuse(url, headers)

        self._weasyprint = weasyprint
        # Raised, not logged: a template that needs a file it may not have is a mistake.
        self._fetcher = RefuseEverything(fail_on_errors=True)

    def _document(self, html: str) -> Any:
        try:
            return self._weasyprint.HTML(string=html, url_fetcher=self._fetcher).render(
                pdf_tags=True
            )
        except BaseException as error:
            if isinstance(error, (KeyboardInterrupt, SystemExit)):
                raise
            # FatalURLFetchingError derives from BaseException, not Exception.
            raise RenderError(f"rendering failed: {type(error).__name__}") from error

    def pages(self, html: str) -> int:
        return len(self._document(html).pages)

    def pdf(self, html: str) -> bytes:
        data: bytes = self._document(html).write_pdf()
        return data


def available() -> bool:
    """Whether a PDF can be made in this process."""
    try:
        WeasyRenderer()
    except RenderError:
        return False
    return True


# --- Reading the PDF back


@dataclass(frozen=True)
class PdfFacts:
    pages: int
    text: str
    fonts: tuple[str, ...]
    images: int


def read_pdf(data: bytes) -> PdfFacts:
    """What the finished file holds, read with a library that had no part in making it."""
    from pypdf import PdfReader  # only the worker reads a PDF

    reader = PdfReader(io.BytesIO(data))
    fonts: set[str] = set()
    images = 0
    texts = []
    for page in reader.pages:
        texts.append(page.extract_text() or "")
        resources = page.get("/Resources")
        resources = resources.get_object() if resources is not None else {}
        for font in (resources.get("/Font") or {}).values():
            name = str(font.get_object().get("/BaseFont", ""))
            # A subset font is named "ABCDEF+Family-Style".
            fonts.add(name.lstrip("/").split("+", 1)[-1])
        images += len(page.images)
    return PdfFacts(len(reader.pages), "\n".join(texts), tuple(sorted(fonts)), images)


@dataclass(frozen=True)
class TextCheck:
    matches: bool
    # Where the two first differ, with a little of each around it. Empty when they match.
    expected_near: str = ""
    found_near: str = ""


def compare_text(expected: str, found: str) -> TextCheck:
    want, got = normalised(expected), normalised(found)
    if want == got:
        return TextCheck(True)
    at = next(
        (index for index, (a, b) in enumerate(zip(want, got, strict=False)) if a != b),
        min(len(want), len(got)),
    )
    start = max(0, at - 30)
    return TextCheck(False, want[start : at + 30], got[start : at + 30])


# --- Fitting the CV into two pages


@dataclass
class Rendered:
    """A finished PDF and what was checked on it."""

    cv: CvDocument
    html: str
    pdf: bytes
    pages: int
    text: TextCheck
    fonts: tuple[str, ...]
    images: int
    # Keys of the bullets left out to fit, in the order they were dropped.
    dropped: list[str] = field(default_factory=list)

    @property
    def problems(self) -> list[str]:
        """Machine-readable reasons this PDF must not be sent. Empty when it may."""
        found = []
        if self.pages > MAX_PAGES:
            found.append("too_long")
        if not self.text.matches:
            found.append("text_layer_mismatch")
        if self.images:
            found.append("has_images")
        if not any(font.startswith(FONT_FAMILY) for font in self.fonts):
            # The image lost its font and another stood in: the layout is not the one checked.
            found.append("font_missing")
        return found


def drop_order(cv: CvDocument) -> list[str]:
    """Bullet keys in the order they go when the CV is too long: the highest priority number
    first, and among equals the one further down the page."""
    bullets = list(enumerate(cv.bullets()))
    ordered = sorted(bullets, key=lambda item: (-item[1].priority, -item[0]))
    return [bullet.key for _, bullet in ordered]


def fit(
    cv: CvDocument,
    renderer: Renderer,
    *,
    max_pages: int = MAX_PAGES,
    reader: Callable[[bytes], PdfFacts] = read_pdf,
) -> Rendered:
    """Render the CV, dropping as few bullets as it takes to fit in ``max_pages``.

    Dropping a bullet never makes a single-column CV longer, so the fewest to drop is found by
    halving instead of one render per bullet. When even dropping every bullet is not enough,
    the result keeps them all and says it is too long: that is the person's to fix.
    """
    order = drop_order(cv)
    if any(not key for key in order) or len(set(order)) != len(order):
        raise ValueError("every bullet needs its own key to be dropped by")

    def pages_without(count: int) -> int:
        return renderer.pages(render_html(cv.without(set(order[:count]))))

    count = 0
    if pages_without(0) > max_pages:
        low, high = 1, len(order)
        if pages_without(high) > max_pages:
            count = 0
        else:
            while low < high:
                middle = (low + high) // 2
                if pages_without(middle) <= max_pages:
                    high = middle
                else:
                    low = middle + 1
            count = low

    final = cv.without(set(order[:count]))
    html = render_html(final)
    data = renderer.pdf(html)
    facts = reader(data)
    return Rendered(
        cv=final,
        html=html,
        pdf=data,
        pages=facts.pages,
        text=compare_text(visible_text(html), facts.text),
        fonts=facts.fonts,
        images=facts.images,
        dropped=order[:count],
    )
