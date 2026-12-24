from datetime import datetime, timedelta, timezone
from typing import List
from uuid import UUID

from app.application.interfaces.medicine_assistant import (
    AssistantAnswer, ChatTurn, Language, MedicineAssistant,
)
from app.domain.repositories.medicine_knowledge_repository import AssistantUsageRepository

DISCLAIMER = {
    "en": "General information from trusted health documents, not medical "
          "advice. Always follow your doctor or pharmacist, and ask them before "
          "starting, stopping or changing a medicine.",
    "ne": "यो विश्वसनीय स्वास्थ्य कागजातबाट लिइएको सामान्य जानकारी हो, चिकित्सकीय सल्लाह "
          "होइन। सधैँ आफ्नो डाक्टर वा फार्मेसीको सल्लाह मान्नुहोस्, र औषधि सुरु गर्न, "
          "रोक्न वा फेर्नुअघि उहाँहरूलाई सोध्नुहोस्।",
}


class DailyLimitReachedError(Exception):
    def __init__(self, limit: int):
        super().__init__(f"daily limit of {limit} questions reached")
        self.limit = limit


class AskMedicineQuestionUseCase:
    """Answers a question about medicines from the trusted documents.

    Each user may ask a limited number of questions per 24 hours: every
    answer costs a language-model call.
    """

    def __init__(
        self,
        assistant: MedicineAssistant,
        usage: AssistantUsageRepository,
        daily_limit: int,
    ):
        self.assistant = assistant
        self.usage = usage
        self.daily_limit = daily_limit

    async def execute(
        self,
        user_id: UUID,
        question: str,
        history: List[ChatTurn],
        language: Language,
    ) -> AssistantAnswer:
        since = datetime.now(timezone.utc) - timedelta(hours=24)
        if await self.usage.count_since(user_id, since) >= self.daily_limit:
            raise DailyLimitReachedError(self.daily_limit)

        answer = await self.assistant.answer(question.strip(), history, language)
        await self.usage.record(user_id, answer.answered_from_documents)
        return answer
