"""The medicine assistant on Google Gemini, with retrieval as a function call
(agentic RAG).

    question -> Gemini -> function_call(search_medicine_documents, query)
             -> pgvector search -> function_response
             -> Gemini (may search again, up to ASSISTANT_MAX_SEARCHES)
             -> answer citing passages as [n]

Gemini chooses the search queries, so a Nepali question or a brand name
becomes an English generic-name query (the embedding model is English only).
The SDK's automatic function calling is off: this loop runs the search
itself, numbers the passages and caps the number of searches.
"""
import logging
from typing import List

import httpx
from google import genai
from google.genai import errors, types

from app.application.interfaces.embedding_service import EmbeddingService
from app.application.interfaces.medicine_assistant import (
    AssistantAnswer, AssistantUnavailableError, ChatTurn, Language, MedicineAssistant,
)
from app.domain.repositories.medicine_knowledge_repository import MedicineKnowledgeRepository
from app.domain.services.citations import strip_citations
from app.infrastructure.llm.medicine_prompts import (
    LANGUAGE_INSTRUCTIONS, REFUSAL_REPLY, SEARCH_TOOL, SYSTEM_PROMPT,
)
from app.infrastructure.llm.passage_search import PassageSearch

logger = logging.getLogger(__name__)

SEARCH_FUNCTION = types.FunctionDeclaration(
    name=SEARCH_TOOL["name"],
    description=SEARCH_TOOL["description"],
    parameters_json_schema=SEARCH_TOOL["input_schema"],
)

# Gemini stopped because of its safety filters, not because it finished.
_BLOCKED = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION"}


class GeminiMedicineAssistant(MedicineAssistant):
    def __init__(
        self,
        client: genai.Client,
        knowledge: MedicineKnowledgeRepository,
        embedder: EmbeddingService,
        model: str,
        max_searches: int,
        search_results: int,
        min_similarity: float,
        fallback_model: str | None = None,
    ):
        self.client = client
        self.knowledge = knowledge
        self.embedder = embedder
        self.model = model
        self.fallback_model = fallback_model
        self.max_searches = max_searches
        self.search_results = search_results
        self.min_similarity = min_similarity

    async def answer(
        self, question: str, history: List[ChatTurn], language: Language
    ) -> AssistantAnswer:
        contents = self._history(history)
        contents.append(types.Content(role="user", parts=[types.Part.from_text(text=question)]))
        search = PassageSearch(
            self.knowledge, self.embedder, self.search_results, self.min_similarity,
        )
        self._model = self.model    # may switch to the fallback for this answer

        for round_ in range(self.max_searches + 1):
            last_round = round_ == self.max_searches
            response = await self._generate(
                contents,
                language,
                # Out of searches: it must answer with what it has.
                mode="NONE" if last_round else "AUTO",
            )
            if self._blocked(response):
                return AssistantAnswer(text=REFUSAL_REPLY[language])

            calls = response.function_calls or []
            if not calls:
                break

            # The model's turn goes back unchanged (it carries the thought
            # signatures Gemini needs to continue its reasoning).
            contents.append(response.candidates[0].content)
            parts = []
            for call in calls:
                query = str((call.args or {}).get("query", "")).strip()
                result = await search.run(query) if query else "The query was empty."
                parts.append(types.Part.from_function_response(
                    name=call.name, id=call.id, response={"result": result},
                ))
            contents.append(types.Content(role="user", parts=parts))

        text = self._text(response)
        sources = search.cited_sources(text)
        return AssistantAnswer(text=text, sources=sources, not_covered=search.not_covered(sources))

    async def _generate(self, contents, language: Language, mode: str):
        config = types.GenerateContentConfig(
            system_instruction=f"{SYSTEM_PROMPT}\n\n{LANGUAGE_INSTRUCTIONS[language]}",
            tools=[types.Tool(function_declarations=[SEARCH_FUNCTION])],
            tool_config=types.ToolConfig(
                function_calling_config=types.FunctionCallingConfig(mode=mode),
            ),
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            max_output_tokens=8192,
        )
        try:
            try:
                return await self.client.aio.models.generate_content(
                    model=self._model, contents=contents, config=config,
                )
            except errors.APIError as e:
                # Overloaded (503) or over quota (429): the smaller model
                # usually still answers. It is kept for the rest of the answer.
                if e.code not in (429, 503) or not self.fallback_model \
                        or self._model == self.fallback_model:
                    raise
                logger.warning("%s unavailable (%s), using %s", self._model, e.code, self.fallback_model)
                self._model = self.fallback_model
                return await self.client.aio.models.generate_content(
                    model=self._model, contents=contents, config=config,
                )
        except errors.APIError as e:
            logger.error("Gemini API error %s: %s", e.code, e.message)
            if e.code in (429, 503):
                raise AssistantUnavailableError("the assistant is busy, try again in a minute") from e
            raise AssistantUnavailableError("the assistant is not available right now") from e
        except httpx.HTTPError as e:
            logger.error("cannot reach the Gemini API: %s", e)
            raise AssistantUnavailableError("the assistant is not available right now") from e

    @staticmethod
    def _blocked(response) -> bool:
        feedback = getattr(response, "prompt_feedback", None)
        if feedback is not None and getattr(feedback, "block_reason", None):
            logger.info("Gemini blocked the question: %s", feedback.block_reason)
            return True
        if not response.candidates:
            return True
        reason = response.candidates[0].finish_reason
        name = getattr(reason, "name", str(reason or ""))
        if name in _BLOCKED:
            logger.info("Gemini stopped the answer: %s", name)
            return True
        return False

    @staticmethod
    def _text(response) -> str:
        content = response.candidates[0].content if response.candidates else None
        parts = (content.parts if content else None) or []
        # Thought summaries are not part of the answer.
        return "".join(p.text for p in parts if p.text and not p.thought).strip()

    @staticmethod
    def _history(history: List[ChatTurn]) -> List[types.Content]:
        contents = [
            types.Content(
                role="model" if t.role == "assistant" else "user",
                parts=[types.Part.from_text(
                    text=strip_citations(t.content) if t.role == "assistant" else t.content
                )],
            )
            for t in history
            if t.content.strip()
        ]
        while contents and contents[0].role != "user":   # must start with the user
            contents.pop(0)
        return contents
