"""Turning on the pgvector extension the knowledge base needs."""
import logging

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

logger = logging.getLogger(__name__)


class KnowledgeBaseStatus:
    """Set at startup. False when the database has no pgvector: the rest of
    the API works, and the assistant answers 503."""
    ready: bool = False


async def enable_pgvector(engine: AsyncEngine) -> bool:
    try:
        # Its own transaction: a failure must not abort the startup one.
        async with engine.begin() as conn:
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        return True
    except Exception as e:  # missing extension or no permission to create it
        logger.warning("pgvector is not available, medicine assistant disabled: %s", e)
        return False
