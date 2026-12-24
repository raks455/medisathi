from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import List, Literal

from app.domain.entities.medicine_knowledge import KnowledgePassage

Language = Literal["en", "ne"]


@dataclass(frozen=True)
class ChatTurn:
    role: Literal["user", "assistant"]
    content: str


@dataclass(frozen=True)
class CitedSource:
    number: int                  # the [n] used in the answer
    passage: KnowledgePassage


@dataclass(frozen=True)
class AssistantAnswer:
    text: str
    sources: List[CitedSource] = field(default_factory=list)
    # A health or medicine question the documents did not cover.
    not_covered: bool = False

    @property
    def answered_from_documents(self) -> bool:
        return bool(self.sources)


class AssistantUnavailableError(Exception):
    """The language model could not be reached or refused to work."""


class MedicineAssistant(ABC):
    @abstractmethod
    async def answer(
        self, question: str, history: List[ChatTurn], language: Language
    ) -> AssistantAnswer: ...
