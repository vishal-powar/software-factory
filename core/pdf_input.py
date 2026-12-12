"""PDF input: a problem statement or a change request given as a PDF (docs/handbook/09-change-requests.md).

The PDF is turned into text where it comes in (command line, drop folder, control screen); everything after that
works on the text exactly as if it had been pasted. Reading is local (pypdf): 0 model tokens.
Typed PDFs only: a scanned PDF has no text to read, so it is refused with a clear message (no OCR).
Tables come out as lines of text; images are ignored.
"""
from __future__ import annotations

import io
import re
from pathlib import Path

MAX_BYTES = 10 * 1024 * 1024
MAX_PAGES = 50
MIN_CHARS_PER_PAGE = 20        # below about this per page, the PDF is taken to be scanned (images, page numbers only)


class PdfInputError(ValueError):
    """A PDF that cannot be used; the message is meant for the user."""


def extract_text(source: bytes | Path) -> str:
    """The PDF's text, page by page (a blank line between pages), with whitespace tidied."""
    return extract(source)[0]


def extract(source: bytes | Path) -> tuple[str, int]:
    """(text, number of pages). Raises PdfInputError with a message for the user."""
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError
    data = Path(source).read_bytes() if isinstance(source, (str, Path)) else source
    if len(data) > MAX_BYTES:
        raise PdfInputError(f"This PDF is {len(data) / 1024 / 1024:.1f} MB; the limit is "
                            f"{MAX_BYTES // 1024 // 1024} MB. Paste the text instead.")
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise PdfInputError("This PDF is password-protected. Remove the password or paste the text instead.")
        pages = reader.pages
        if len(pages) > MAX_PAGES:
            raise PdfInputError(f"This PDF has {len(pages)} pages; the limit is {MAX_PAGES} pages. "
                                f"Paste the text instead.")
        texts = [(p.extract_text() or "") for p in pages]
    except PdfInputError:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise PdfInputError(f"This file is not a readable PDF ({type(e).__name__}). Paste the text instead.") from e
    text = _tidy("\n\n".join(texts))
    chars = len(re.sub(r"\s", "", text))
    if chars < 10 or chars < MIN_CHARS_PER_PAGE * (len(texts) - 1):       # a one-line change request is fine
        raise PdfInputError("This PDF has no readable text (it looks scanned). Paste the text instead.")
    return text, len(texts)


def read_instructions(path: Path | str) -> str:
    """A problem statement or change request file: a .pdf is read with extract_text, anything else as text."""
    path = Path(path)
    if path.suffix.lower() == ".pdf":
        return extract_text(path)
    return path.read_text(encoding="utf-8")


def _tidy(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)                 # "regis-\nter" -> "register"
    text = "\n".join(ln.rstrip() for ln in text.split("\n"))
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
