from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator


class ChatTurnIn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=4000)


class AskQuestionRequest(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    language: Literal["en", "ne"] = "en"
    # Earlier messages of this chat, oldest first, so follow-up questions
    # ("and for children?") make sense. Not stored on the server.
    history: List[ChatTurnIn] = Field(default_factory=list, max_length=12)

    @field_validator("question")
    @classmethod
    def not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Please type a question.")
        return v.strip()


class SourceOut(BaseModel):
    number: int
    title: str
    publisher: str
    source: str
    section: Optional[str] = None


class AskQuestionResponse(BaseModel):
    answer: str
    sources: List[SourceOut]
    # False when the answer does not cite any trusted document (e.g. "the
    # documents do not cover this").
    answered_from_documents: bool
    # True only for a health or medicine question the documents do not
    # cover; false for greetings, small talk and app questions.
    not_covered: bool = False
    disclaimer: str
