"""Gemini assistant loop with a fake client (no network)."""
import asyncio
from types import SimpleNamespace
from uuid import uuid4

from google.genai import errors, types

from app.domain.entities.medicine_knowledge import KnowledgePassage
from app.infrastructure.llm.gemini_medicine_assistant import GeminiMedicineAssistant
from app.infrastructure.llm.medicine_prompts import REFUSAL_REPLY
from tests.unit.application.test_medicine_assistant import FakeEmbedder, FakeKnowledge


def passage(text):
    return KnowledgePassage(chunk_id=uuid4(), title="Amlodipine", publisher="NHS",
                            source="https://x", section="Side effects", content=text, similarity=0.8)


def reply(*parts, finish="STOP"):
    content = types.Content(role="model", parts=list(parts))
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=content, finish_reason=finish)])


def call(query, id_="c1"):
    return types.Part(function_call=types.FunctionCall(
        name="search_medicine_documents", args={"query": query}, id=id_))


class FakeGemini:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []
        self.aio = SimpleNamespace(models=SimpleNamespace(generate_content=self._generate))

    async def _generate(self, model, contents, config):
        self.requests.append(SimpleNamespace(model=model, contents=list(contents), config=config))
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def make(client, knowledge, max_searches=4):
    return GeminiMedicineAssistant(
        client=client, knowledge=knowledge, embedder=FakeEmbedder(), model="main",
        fallback_model="lite", max_searches=max_searches, search_results=5, min_similarity=0.6)


def test_function_call_then_cited_answer():
    p = passage("Swollen ankles.")
    client = FakeGemini(reply(call("amlodipine side effects")),
                        reply(types.Part(text="Swollen ankles [1].")))
    answer = asyncio.run(make(client, FakeKnowledge([[p]])).answer("q", [], "en"))
    assert answer.text == "Swollen ankles [1]."
    assert [s.passage for s in answer.sources] == [p]
    response_part = client.requests[1].contents[-1].parts[0].function_response
    assert response_part.id == "c1"
    assert response_part.response["result"].startswith("[1] Amlodipine (NHS) > Side effects")
    assert client.requests[0].config.automatic_function_calling.disable is True


def test_last_round_turns_function_calling_off():
    client = FakeGemini(reply(call("a")), reply(types.Part(text="Answer.")))
    asyncio.run(make(client, FakeKnowledge([[passage("x")]]), max_searches=1).answer("q", [], "en"))
    modes = [r.config.tool_config.function_calling_config.mode for r in client.requests]
    assert [str(getattr(m, "value", m)) for m in modes] == ["AUTO", "NONE"]


def test_safety_stop_gives_fixed_reply():
    client = FakeGemini(reply(types.Part(text=""), finish="SAFETY"))
    answer = asyncio.run(make(client, FakeKnowledge([])).answer("q", [], "ne"))
    assert answer.text == REFUSAL_REPLY["ne"]


def test_overloaded_model_falls_back_and_stays_on_it():
    overloaded = errors.ServerError(503, {"error": {"code": 503, "message": "busy", "status": "UNAVAILABLE"}})
    client = FakeGemini(overloaded, reply(call("a")), reply(types.Part(text="Ok.")))
    asyncio.run(make(client, FakeKnowledge([[passage("x")]])).answer("q", [], "en"))
    assert [r.model for r in client.requests] == ["main", "lite", "lite"]
