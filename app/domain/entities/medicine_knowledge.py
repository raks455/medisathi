"""The library of trusted medicine documents the assistant answers from."""
from dataclasses import dataclass, field
from typing import List, Optional
from uuid import UUID


@dataclass(frozen=True)
class KnowledgeDocument:
    """One trusted document, e.g. a patient leaflet or formulary page."""
    file_name: str
    title: str
    publisher: str
    source: str          # URL or full citation, shown to the user
    content_hash: str    # sha256 of the file, to skip unchanged files on re-import


@dataclass(frozen=True)
class KnowledgeChunk:
    """A piece of a document small enough to embed and to quote."""
    index: int
    section: Optional[str]
    content: str
    embedding: List[float] = field(default_factory=list, repr=False)


@dataclass(frozen=True)
class KnowledgePassage:
    """A chunk found by a search, with the document it comes from."""
    chunk_id: UUID
    title: str
    publisher: str
    source: str
    section: Optional[str]
    content: str
    similarity: float    # cosine similarity, 1.0 = same meaning
