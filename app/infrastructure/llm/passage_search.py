"""The search tool's work, shared by every model provider.

Runs one search for the model, numbers the passages it returns, and turns the
[n] citations in the final answer back into sources.
"""
import logging
from typing import Dict, List
from uuid import UUID

from app.application.interfaces.embedding_service import EmbeddingService
from app.application.interfaces.medicine_assistant import CitedSource
from app.domain.entities.medicine_knowledge import KnowledgePassage
from app.domain.repositories.medicine_knowledge_repository import MedicineKnowledgeRepository
from app.domain.services.citations import cited_numbers
from app.infrastructure.llm.medicine_prompts import NO_RESULTS

logger = logging.getLogger(__name__)


class PassageSearch:
    """One per answer: passage [n] is the n-th distinct passage shown."""

    def __init__(
        self,
        knowledge: MedicineKnowledgeRepository,
        embedder: EmbeddingService,
        limit: int,
        min_similarity: float,
    ):
        self.knowledge = knowledge
        self.embedder = embedder
        self.limit = limit
        self.min_similarity = min_similarity
        self.passages: List[KnowledgePassage] = []
        self.queries: List[str] = []
        self._numbers: Dict[UUID, int] = {}

    async def run(self, query: str) -> str:
        """The tool result text for one search."""
        self.queries.append(query)
        found = await self.knowledge.search(
            await self.embedder.embed_query(query),
            limit=self.limit,
            min_similarity=self.min_similarity,
        )
        logger.info("assistant search %r -> %d passages", query, len(found))
        if not found:
            return NO_RESULTS

        parts = []
        for p in found:
            # A passage found by two searches keeps its first number.
            if p.chunk_id not in self._numbers:
                self.passages.append(p)
                self._numbers[p.chunk_id] = len(self.passages)
            label = f"{p.title} ({p.publisher})" + (f" > {p.section}" if p.section else "")
            parts.append(f"[{self._numbers[p.chunk_id]}] {label}\n{p.content}")
        return "\n\n".join(parts)

    def not_covered(self, sources: List[CitedSource]) -> bool:
        """True when the model looked up a health or medicine question and
        cited nothing: the app then suggests asking a pharmacist or doctor.
        Greetings and small talk need no search, and app questions are
        searched with "MediSathi" in the query, so neither counts."""
        if sources:
            return False
        return any("medisathi" not in q.lower() for q in self.queries)

    def cited_sources(self, answer: str) -> List[CitedSource]:
        return [
            CitedSource(number=n, passage=self.passages[n - 1])
            for n in cited_numbers(answer, len(self.passages))
        ]
