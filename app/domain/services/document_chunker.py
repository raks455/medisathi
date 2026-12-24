"""Splits a trusted medicine document into chunks for retrieval.

Documents are Markdown files that start with a small header:

    ---
    title: Paracetamol
    publisher: NHS
    source: https://www.nhs.uk/medicines/paracetamol-for-adults/
    ---
    ## What it is for
    ...

Chunks follow the document's headings, so a chunk is about one thing
("Side effects", "Pregnancy") and its heading can be shown as the source.
A long section is split at paragraph breaks into pieces of about
`max_chars`, and each piece repeats the end of the one before it
(`overlap`), so a sentence cut at a boundary is still found whole.
"""
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

REQUIRED_FIELDS = ("title", "publisher", "source")

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")


class DocumentFormatError(ValueError):
    pass


@dataclass(frozen=True)
class TextChunk:
    section: Optional[str]
    content: str


def parse_document(text: str) -> Tuple[Dict[str, str], str]:
    """The header fields and the body of a document.

    A document without a title, publisher and source is refused: the
    assistant must be able to say where every answer comes from.
    """
    text = text.lstrip("\ufeff").replace("\r\n", "\n")
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        raise DocumentFormatError("missing the '---' header with title, publisher and source")
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        raise DocumentFormatError("the header is not closed with '---'") from None

    fields: Dict[str, str] = {}
    for line in lines[1:end]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, value = line.partition(":")
        if not sep:
            raise DocumentFormatError(f"header line without ':': {line!r}")
        fields[key.strip().lower()] = value.strip().strip('"').strip("'")

    missing = [f for f in REQUIRED_FIELDS if not fields.get(f)]
    if missing:
        raise DocumentFormatError(f"header is missing: {', '.join(missing)}")
    return fields, "\n".join(lines[end + 1:]).strip()


def chunk_markdown(body: str, max_chars: int = 1200, overlap: int = 150) -> List[TextChunk]:
    if overlap >= max_chars:
        raise ValueError("overlap must be smaller than max_chars")
    chunks: List[TextChunk] = []
    for section, text in _sections(body):
        for piece in _split(text, max_chars, overlap):
            chunks.append(TextChunk(section=section, content=piece))
    return chunks


def _sections(body: str) -> List[Tuple[Optional[str], str]]:
    """(heading path, text) for each part of the document.

    The heading path joins the parent headings, e.g. "Side effects > Serious
    side effects", so a chunk keeps its context when read on its own.
    """
    result: List[Tuple[Optional[str], str]] = []
    path: List[Tuple[int, str]] = []
    current: List[str] = []

    def flush():
        text = "\n".join(current).strip()
        if text:
            heading = " > ".join(title for _, title in path) or None
            result.append((heading, text))
        current.clear()

    for line in body.split("\n"):
        match = _HEADING.match(line)
        if match:
            flush()
            level = len(match.group(1))
            while path and path[-1][0] >= level:
                path.pop()
            path.append((level, match.group(2)))
        else:
            current.append(line)
    flush()
    return result


def _split(text: str, max_chars: int, overlap: int) -> List[str]:
    if len(text) <= max_chars:
        return [text]

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    # A paragraph longer than a chunk is cut at sentence ends instead.
    units: List[str] = []
    for p in paragraphs:
        if len(p) <= max_chars:
            units.append(p)
        else:
            units.extend(_split_long(p, max_chars))

    pieces: List[str] = []
    current = ""
    for unit in units:
        candidate = f"{current}\n\n{unit}" if current else unit
        if len(candidate) <= max_chars:
            current = candidate
            continue
        pieces.append(current)
        tail = _tail(current, overlap)
        current = f"{tail}\n\n{unit}" if tail and len(tail) + len(unit) + 2 <= max_chars else unit
    if current:
        pieces.append(current)
    return pieces


def _split_long(paragraph: str, max_chars: int) -> List[str]:
    sentences = re.split(r"(?<=[.!?।])\s+", paragraph)
    parts: List[str] = []
    current = ""
    for s in sentences:
        while len(s) > max_chars:          # one enormous "sentence"
            if current:
                parts.append(current)
                current = ""
            parts.append(s[:max_chars])
            s = s[max_chars:]
        candidate = f"{current} {s}".strip()
        if len(candidate) <= max_chars:
            current = candidate
        else:
            parts.append(current)
            current = s
    if current:
        parts.append(current)
    return parts


def _tail(text: str, overlap: int) -> str:
    """The last `overlap` characters, starting at a word boundary."""
    if overlap <= 0 or len(text) <= overlap:
        return ""
    tail = text[-overlap:]
    space = tail.find(" ")
    return tail[space + 1:].strip() if space != -1 else tail.strip()
