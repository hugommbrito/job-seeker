"""Getting the text out of a document a person uploads to fill their experience bank.

Text is taken in code, not by the model: what the model is shown is then exactly what its
answer is checked against, word for word. A file with no text layer (a scan) is said to be
unreadable instead of being guessed at; the person can paste the text.

Parsing an uploaded file is work on untrusted bytes, so it runs in the worker under its time
limit, never in a request, and is bounded in pages and in characters.
"""

from __future__ import annotations

import io
import logging
import unicodedata
from pathlib import PurePosixPath

import pypdf
from pypdf.errors import PyPdfError

logger = logging.getLogger(__name__)

# What an import may be: a document with a text layer, or plain text.
ACCEPTED_SUFFIXES = (".pdf", ".txt", ".md")
# A CV runs to a few pages and a profile export to a dozen. More than this is not one of them,
# and reading it would only be slow.
MAX_PAGES = 30
# About ten thousand tokens. The model copies most of it back, so this also bounds the answer.
MAX_TEXT_CHARS = 40_000
# Less than this from a whole file means there was no text layer to read.
MIN_TEXT_CHARS = 100


class Unreadable(ValueError):
    """No usable text came out of the document. ``reason`` is machine-readable."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def clean(text: str) -> str:
    """Text as stored and shown: composed characters, no control characters, tidy blank lines."""
    text = unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n")
    kept = "".join(char for char in text if char in "\n\t" or unicodedata.category(char)[0] != "C")
    lines = [line.rstrip() for line in kept.split("\n")]
    tidy: list[str] = []
    for line in lines:
        if line or (tidy and tidy[-1]):
            tidy.append(line)
    return "\n".join(tidy).strip()


def _pdf_text(content: bytes) -> str:
    try:
        reader = pypdf.PdfReader(io.BytesIO(content))
        if reader.is_encrypted:
            raise Unreadable("encrypted")
        if len(reader.pages) > MAX_PAGES:
            raise Unreadable("too_long")
        return "\n\n".join(page.extract_text() or "" for page in reader.pages)
    except Unreadable:
        raise
    except (PyPdfError, ValueError, KeyError, TypeError, RecursionError) as error:
        # A damaged or hostile file. The class only: a message can quote the file.
        logger.info("a document could not be parsed: %s", type(error).__name__)
        raise Unreadable("damaged") from error


def _plain_text(content: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise Unreadable("damaged")


def document_text(filename: str, content: bytes) -> str:
    """The text of an uploaded document, or ``Unreadable`` with the reason."""
    suffix = PurePosixPath(filename.lower()).suffix
    raw = _pdf_text(content) if suffix == ".pdf" else _plain_text(content)
    return checked(raw)


def checked(raw: str) -> str:
    """Clean text that is long enough to be a document and short enough to be read."""
    text = clean(raw)
    if len(text) < MIN_TEXT_CHARS:
        raise Unreadable("no_text")
    if len(text) > MAX_TEXT_CHARS:
        raise Unreadable("too_long")
    return text
