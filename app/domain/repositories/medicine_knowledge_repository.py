from abc import ABC, abstractmethod
from datetime import datetime
from typing import Iterable, List, Optional
from uuid import UUID

from app.domain.entities.medicine_knowledge import (
    KnowledgeChunk, KnowledgeDocument, KnowledgePassage,
)


class MedicineKnowledgeRepository(ABC):
    @abstractmethod
    async def search(
        self, embedding: List[float], limit: int, min_similarity: float
    ) -> List[KnowledgePassage]:
        """The chunks closest in meaning to the embedding, best first."""

    @abstractmethod
    async def content_hash(self, file_name: str) -> Optional[str]:
        """Hash of the stored version of a file, None when not imported."""

    @abstractmethod
    async def replace_document(
        self, document: KnowledgeDocument, chunks: List[KnowledgeChunk]
    ) -> None:
        """Stores a document and its chunks, replacing an earlier version."""

    @abstractmethod
    async def delete_except(self, file_names: Iterable[str]) -> int:
        """Deletes documents whose file is not listed. Returns how many."""


class AssistantUsageRepository(ABC):
    """Counts questions per user, to cap the cost of the assistant.

    Only the time and whether an answer was found are kept, not the question:
    questions about medicines are health information.
    """

    @abstractmethod
    async def count_since(self, user_id: UUID, since: datetime) -> int: ...

    @abstractmethod
    async def record(self, user_id: UUID, answered_from_documents: bool) -> None: ...
