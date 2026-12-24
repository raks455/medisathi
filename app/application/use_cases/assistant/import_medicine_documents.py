"""Imports the trusted medicine documents into the knowledge base."""
import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

from app.application.interfaces.embedding_service import EmbeddingService
from app.domain.entities.medicine_knowledge import KnowledgeChunk, KnowledgeDocument
from app.domain.repositories.medicine_knowledge_repository import MedicineKnowledgeRepository
from app.domain.services.document_chunker import (
    DocumentFormatError, chunk_markdown, parse_document,
)

DOCUMENT_SUFFIXES = {".md", ".txt"}


@dataclass
class ImportReport:
    imported: List[str] = field(default_factory=list)
    unchanged: List[str] = field(default_factory=list)
    rejected: List[str] = field(default_factory=list)   # "file: reason"
    deleted: int = 0
    chunks: int = 0


class ImportMedicineDocumentsUseCase:
    def __init__(self, repository: MedicineKnowledgeRepository, embedder: EmbeddingService):
        self.repository = repository
        self.embedder = embedder

    async def execute(self, folder: Path, prune: bool = False) -> ImportReport:
        report = ImportReport()
        # Files starting with "_" (such as the template) are not imported.
        files = sorted(
            p for p in folder.iterdir()
            if p.is_file() and p.suffix.lower() in DOCUMENT_SUFFIXES and not p.name.startswith("_")
        )
        for path in files:
            raw = path.read_bytes()
            digest = hashlib.sha256(raw).hexdigest()
            if await self.repository.content_hash(path.name) == digest:
                report.unchanged.append(path.name)
                continue
            try:
                fields, body = parse_document(raw.decode("utf-8"))
            except (DocumentFormatError, UnicodeDecodeError) as e:
                report.rejected.append(f"{path.name}: {e}")
                continue

            pieces = chunk_markdown(body)
            if not pieces:
                report.rejected.append(f"{path.name}: no text after the header")
                continue

            # The title and section are embedded with the text, so "side
            # effects of amlodipine" finds a chunk that only says "ankle
            # swelling" under the heading "Side effects" of "Amlodipine".
            texts = [
                "\n".join(filter(None, [fields["title"], piece.section, piece.content]))
                for piece in pieces
            ]
            vectors = await self.embedder.embed_passages(texts)
            chunks = [
                KnowledgeChunk(index=i, section=p.section, content=p.content, embedding=v)
                for i, (p, v) in enumerate(zip(pieces, vectors))
            ]
            await self.repository.replace_document(
                KnowledgeDocument(
                    file_name=path.name,
                    title=fields["title"],
                    publisher=fields["publisher"],
                    source=fields["source"],
                    content_hash=digest,
                ),
                chunks,
            )
            report.imported.append(path.name)
            report.chunks += len(chunks)

        if prune:
            report.deleted = await self.repository.delete_except(p.name for p in files)
        return report
