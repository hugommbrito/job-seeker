"""Turning what a source sends into plain text.

Ported from the rental monitor's `extraction/normalize.ts`, with one order reversed. That
project stripped tags first and decoded entities second, which is right for a body sent as
HTML. Greenhouse sends its HTML entity-escaped ("&lt;p&gt;"): stripping tags first finds none,
and decoding afterwards leaves every tag in the text. So an escaped body is decoded first.

Block-level tags become line breaks instead of vanishing, so that "...Python</li><li>No
relocation..." does not become "Python No relocation" and read as one statement.
"""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser

_BLOCK = frozenset(
    {
        "p", "div", "li", "ul", "ol", "br", "tr", "table", "section", "article", "header",
        "footer", "blockquote", "pre", "hr", "h1", "h2", "h3", "h4", "h5", "h6", "nav", "main",
        "aside", "form", "dl", "dt", "dd", "td", "th", "figure",
    }
)  # fmt: skip
# Their content is not text a person reads on the page.
_SKIPPED = frozenset({"script", "style", "noscript", "template", "head"})

# Spaces and tabs, and the no-break space that HTML uses for both.
_SPACES = re.compile(r"[ \t\r\f\v\xa0]+")
_BLANK_LINES = re.compile(r"\n\s*\n+")


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skipping = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIPPED:
            self._skipping += 1
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIPPED:
            self._skipping = max(0, self._skipping - 1)
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skipping:
            self.parts.append(data)


def html_to_text(markup: str, *, escaped: bool = False) -> str:
    """The text of an HTML fragment, one block per line.

    ``escaped`` says the fragment arrived entity-escaped and must be decoded before its tags
    can be seen. Only the source knows which it sends; guessing would decode a posting that
    writes "&lt;" on purpose.
    """
    if escaped:
        markup = html.unescape(markup)
    parser = _Text()
    parser.feed(markup)
    parser.close()
    text = "".join(parser.parts)
    lines = [_SPACES.sub(" ", line).strip() for line in text.split("\n")]
    return _BLANK_LINES.sub("\n\n", "\n".join(lines)).strip()


def tidy(text: str) -> str:
    """Plain text from a source, with its spacing made regular and nothing else changed."""
    lines = [_SPACES.sub(" ", line).strip() for line in text.replace("\r\n", "\n").split("\n")]
    return _BLANK_LINES.sub("\n\n", "\n".join(lines)).strip()
