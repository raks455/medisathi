from abc import ABC, abstractmethod
from typing import List


class EmbeddingService(ABC):
    """Turns text into vectors whose distance reflects meaning."""

    @property
    @abstractmethod
    def dimensions(self) -> int: ...

    @abstractmethod
    async def embed_query(self, text: str) -> List[float]:
        """A search question."""

    @abstractmethod
    async def embed_passages(self, texts: List[str]) -> List[List[float]]:
        """Pieces of documents to be searched."""
