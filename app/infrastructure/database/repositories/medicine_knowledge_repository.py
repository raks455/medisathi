import uuid
from datetime import datetime
from typing import Iterable, List, Optional
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.medicine_knowledge import (
    KnowledgeChunk, KnowledgeDocument, KnowledgePassage,
)
from app.domain.repositories.medicine_knowledge_repository import (
    AssistantUsageRepository, MedicineKnowledgeRepository,
)
from app.infrastructure.database.models.medicine_knowledge import (
    AssistantQuestionModel, MedicineChunkModel, MedicineDocumentModel,
)


class SQLAlchemyMedicineKnowledgeRepository(MedicineKnowledgeRepository):
    def __init__(self, session: AsyncSession):
        self.session = session

    async def search(
        self, embedding: List[float], limit: int, min_similarity: float
    ) -> List[KnowledgePassage]:
        # Cosine distance (pgvector's <=> operator): 0 = same direction.
        # Ordering by it lets Postgres use the HNSW index.
        distance = MedicineChunkModel.embedding.cosine_distance(embedding).label("distance")
        rows = await self.session.execute(
            select(MedicineChunkModel, MedicineDocumentModel, distance)
            .join(MedicineDocumentModel, MedicineChunkModel.document_id == MedicineDocumentModel.id)
            .order_by(distance)
            .limit(limit)
        )
        passages = []
        for chunk, doc, dist in rows.all():
            similarity = 1.0 - float(dist)
            if similarity < min_similarity:
                continue
            passages.append(KnowledgePassage(
                chunk_id=chunk.id,
                title=doc.title,
                publisher=doc.publisher,
                source=doc.source,
                section=chunk.section,
                content=chunk.content,
                similarity=similarity,
            ))
        return passages

    async def content_hash(self, file_name: str) -> Optional[str]:
        return await self.session.scalar(
            select(MedicineDocumentModel.content_hash)
            .where(MedicineDocumentModel.file_name == file_name)
        )

    async def replace_document(
        self, document: KnowledgeDocument, chunks: List[KnowledgeChunk]
    ) -> None:
        # Chunks go with the document (ON DELETE CASCADE).
        await self.session.execute(
            delete(MedicineDocumentModel)
            .where(MedicineDocumentModel.file_name == document.file_name)
        )
        doc_id = uuid.uuid4()
        self.session.add(MedicineDocumentModel(
            id=doc_id,
            file_name=document.file_name,
            title=document.title,
            publisher=document.publisher,
            source=document.source,
            content_hash=document.content_hash,
        ))
        await self.session.flush()
        self.session.add_all([
            MedicineChunkModel(
                document_id=doc_id,
                chunk_index=c.index,
                section=c.section[:500] if c.section else None,
                content=c.content,
                embedding=c.embedding,
            )
            for c in chunks
        ])
        await self.session.commit()

    async def delete_except(self, file_names: Iterable[str]) -> int:
        keep = list(file_names)
        stmt = delete(MedicineDocumentModel)
        if keep:
            stmt = stmt.where(MedicineDocumentModel.file_name.not_in(keep))
        result = await self.session.execute(stmt)
        await self.session.commit()
        return result.rowcount or 0


class SQLAlchemyAssistantUsageRepository(AssistantUsageRepository):
    def __init__(self, session: AsyncSession):
        self.session = session

    async def count_since(self, user_id: UUID, since: datetime) -> int:
        return await self.session.scalar(
            select(func.count())
            .select_from(AssistantQuestionModel)
            .where(
                AssistantQuestionModel.user_id == user_id,
                AssistantQuestionModel.created_at >= since,
            )
        ) or 0

    async def record(self, user_id: UUID, answered_from_documents: bool) -> None:
        self.session.add(AssistantQuestionModel(
            user_id=user_id, answered_from_documents=answered_from_documents,
        ))
        await self.session.commit()
