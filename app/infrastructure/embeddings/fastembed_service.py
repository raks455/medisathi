"""Embeddings computed on this server with FastEmbed (ONNX, no API key).

The model is small (BAAI/bge-small-en-v1.5: 384 dimensions, ~70 MB) and is
downloaded and loaded on first use. It understands English only, which is why
the assistant writes its search queries in English.
"""
import asyncio
import threading
from typing import List, Optional

from app.application.interfaces.embedding_service import EmbeddingService


class FastEmbedService(EmbeddingService):
    def __init__(self, model_name: str, dimensions: int, cache_dir: Optional[str] = None):
        self.model_name = model_name
        self._dimensions = dimensions
        self.cache_dir = cache_dir
        self._model = None
        self._lock = threading.Lock()

    @property
    def dimensions(self) -> int:
        return self._dimensions

    def _load(self):
        with self._lock:
            if self._model is None:
                from fastembed import TextEmbedding  # heavy import, only when used
                self._model = TextEmbedding(self.model_name, cache_dir=self.cache_dir)
        return self._model

    async def warm_up(self) -> None:
        await asyncio.to_thread(self._load)

    async def embed_query(self, text: str) -> List[float]:
        def run():
            # query_embed adds the model's "this is a search query" prefix.
            vector = next(iter(self._load().query_embed([text])))
            return self._check(vector.tolist())
        return await asyncio.to_thread(run)

    async def embed_passages(self, texts: List[str]) -> List[List[float]]:
        def run():
            return [self._check(v.tolist()) for v in self._load().passage_embed(texts)]
        return await asyncio.to_thread(run)

    def _check(self, vector: List[float]) -> List[float]:
        if len(vector) != self._dimensions:
            raise ValueError(
                f"{self.model_name} gives {len(vector)} dimensions, "
                f"EMBEDDING_DIMENSIONS is {self._dimensions}"
            )
        return vector
