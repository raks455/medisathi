"""The medicine assistant on Groq (OpenAI-style chat API), used as the
fallback when Gemini is unavailable.

Same design as the Gemini one: the model gets a search function, decides what
to search for, and answers citing passages as [n].
"""
import json
import logging
from typing import List

import groq

from app.application.interfaces.embedding_service import EmbeddingService
from app.application.interfaces.medicine_assistant import (
    AssistantAnswer, AssistantUnavailableError, ChatTurn, Language, MedicineAssistant,
)
from app.domain.repositories.medicine_knowledge_repository import MedicineKnowledgeRepository
from app.domain.services.citations import strip_citations
from app.infrastructure.llm.medicine_prompts import (
    LANGUAGE_INSTRUCTIONS, SEARCH_TOOL, SYSTEM_PROMPT,
)
from app.infrastructure.llm.passage_search import PassageSearch

logger = logging.getLogger(__name__)

SEARCH_FUNCTION = {
    "type": "function",
    "function": {
        "name": SEARCH_TOOL["name"],
        "description": SEARCH_TOOL["description"],
        "parameters": SEARCH_TOOL["input_schema"],
    },
}


class GroqMedicineAssistant(MedicineAssistant):
    def __init__(
        self,
        client: groq.AsyncGroq,
        knowledge: MedicineKnowledgeRepository,
        embedder: EmbeddingService,
        model: str,
        max_searches: int,
        search_results: int,
        min_similarity: float,
    ):
        self.client = client
        self.knowledge = knowledge
        self.embedder = embedder
        self.model = model
        self.max_searches = max_searches
        self.search_results = search_results
        self.min_similarity = min_similarity

    async def answer(
        self, question: str, history: List[ChatTurn], language: Language
    ) -> AssistantAnswer:
        messages: List[dict] = [
            {"role": "system", "content": f"{SYSTEM_PROMPT}\n\n{LANGUAGE_INSTRUCTIONS[language]}"},
            *self._history(history),
            {"role": "user", "content": question},
        ]
        search = PassageSearch(
            self.knowledge, self.embedder, self.search_results, self.min_similarity,
        )

        for round_ in range(self.max_searches + 1):
            last_round = round_ == self.max_searches
            # Out of searches: it must answer with what it has.
            message = await self._complete(messages, "none" if last_round else "auto")
            calls = message.tool_calls or []
            if not calls:
                break

            messages.append({
                "role": "assistant",
                "content": message.content or "",
                "tool_calls": [
                    {"id": c.id, "type": "function",
                     "function": {"name": c.function.name, "arguments": c.function.arguments}}
                    for c in calls
                ],
            })
            for c in calls:
                try:
                    query = str(json.loads(c.function.arguments or "{}").get("query", "")).strip()
                except (json.JSONDecodeError, AttributeError):
                    query = ""
                result = await search.run(query) if query else "The query was missing or invalid."
                messages.append({"role": "tool", "tool_call_id": c.id, "content": result})

        text = (message.content or "").strip()
        sources = search.cited_sources(text)
        return AssistantAnswer(text=text, sources=sources, not_covered=search.not_covered(sources))

    async def _complete(self, messages: List[dict], tool_choice: str):
        try:
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                tools=[SEARCH_FUNCTION],
                tool_choice=tool_choice,
                max_completion_tokens=4096,
            )
        except groq.RateLimitError as e:
            raise AssistantUnavailableError("the assistant is busy, try again in a minute") from e
        except groq.APIStatusError as e:
            logger.error("Groq API error %s: %s", e.status_code, e.message)
            raise AssistantUnavailableError("the assistant is not available right now") from e
        except groq.APIConnectionError as e:
            logger.error("cannot reach the Groq API: %s", e)
            raise AssistantUnavailableError("the assistant is not available right now") from e
        return response.choices[0].message

    @staticmethod
    def _history(history: List[ChatTurn]) -> List[dict]:
        messages = [
            {"role": t.role,
             "content": strip_citations(t.content) if t.role == "assistant" else t.content}
            for t in history
            if t.content.strip()
        ]
        while messages and messages[0]["role"] != "user":   # must start with the user
            messages.pop(0)
        return messages
