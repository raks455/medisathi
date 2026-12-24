from datetime import datetime
from typing import Optional
from uuid import UUID

from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.use_cases.auth.password_reset import ResetCode
from app.infrastructure.database.models.password_reset import PasswordResetCodeModel


class SQLAlchemyPasswordResetRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get(self, user_id: UUID) -> Optional[ResetCode]:
        row = await self.session.get(PasswordResetCodeModel, user_id)
        if row is None:
            return None
        return ResetCode(user_id=row.user_id, code_hash=row.code_hash,
                         sent_at=row.sent_at, expires_at=row.expires_at,
                         attempts=row.attempts)

    async def save(self, user_id: UUID, code_hash: str, sent_at: datetime,
                   expires_at: datetime) -> None:
        """Replaces any earlier code, so only the newest one works."""
        await self.session.execute(
            delete(PasswordResetCodeModel).where(PasswordResetCodeModel.user_id == user_id)
        )
        self.session.add(PasswordResetCodeModel(
            user_id=user_id, code_hash=code_hash, sent_at=sent_at,
            expires_at=expires_at, attempts=0,
        ))
        await self.session.commit()

    async def add_attempt(self, user_id: UUID) -> None:
        await self.session.execute(
            update(PasswordResetCodeModel)
            .where(PasswordResetCodeModel.user_id == user_id)
            .values(attempts=PasswordResetCodeModel.attempts + 1)
        )
        await self.session.commit()

    async def delete(self, user_id: UUID) -> None:
        await self.session.execute(
            delete(PasswordResetCodeModel).where(PasswordResetCodeModel.user_id == user_id)
        )
        await self.session.commit()
