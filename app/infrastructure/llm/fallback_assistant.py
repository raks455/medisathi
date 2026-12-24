import logging
from typing import List

from app.application.interfaces.medicine_assistant import (
    AssistantAnswer, AssistantUnavailableError, ChatTurn, Language, MedicineAssistant,
)

logger = logging.getLogger(__name__)


class FallbackMedicineAssistant(MedicineAssistant):
    """Asks each assistant in turn until one answers (e.g. Gemini, then Groq).

    Free API tiers are often overloaded or out of quota; a second provider
    keeps the feature working.
    """

    def __init__(self, assistants: List[tuple[str, MedicineAssistant]]):
        if not assistants:
            raise ValueError("at least one assistant is needed")
        self.assistants = assistants

    async def answer(
        self, question: str, history: List[ChatTurn], language: Language
    ) -> AssistantAnswer:
        error: AssistantUnavailableError | None = None
        for name, assistant in self.assistants:
            try:
                return await assistant.answer(question, history, language)
            except AssistantUnavailableError as e:
                logger.warning("%s could not answer (%s), trying the next one", name, e)
                error = e
        raise error
