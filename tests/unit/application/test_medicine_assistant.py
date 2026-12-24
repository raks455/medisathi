"""Medicine assistant: tool-calling loop, citations, daily limit and import,
with in-memory fakes (no model API, database or embedding model)."""
import asyncio
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.application.interfaces.medicine_assistant import (
    AssistantAnswer, AssistantUnavailableError, ChatTurn,
)
from app.application.use_cases.assistant.ask_medicine_question import (
    AskMedicineQuestionUseCase, DailyLimitReachedError,
)
from app.application.use_cases.assistant.import_medicine_documents import (
    ImportMedicineDocumentsUseCase,
)
from app.domain.entities.medicine_knowledge import KnowledgePassage
from app.infrastructure.llm.fallback_assistant import FallbackMedicineAssistant
from app.infrastructure.llm.groq_medicine_assistant import GroqMedicineAssistant
from app.infrastructure.llm.medicine_prompts import NO_RESULTS


def run(coro):
    return asyncio.run(coro)


def passage(text, section="Side effects"):
    return KnowledgePassage(
        chunk_id=uuid4(), title="Amlodipine", publisher="NHS",
        source="https://example.org/amlodipine", section=section,
        content=text, similarity=0.8,
    )


class FakeEmbedder:
    dimensions = 3

    def __init__(self):
        self.queries = []
        self.passages = []

    async def embed_query(self, text):
        self.queries.append(text)
        return [0.1, 0.2, 0.3]

    async def embed_passages(self, texts):
        self.passages.extend(texts)
        return [[0.1, 0.2, 0.3] for _ in texts]


class FakeKnowledge:
    def __init__(self, results_per_search):
        self.results = list(results_per_search)
        self.stored = {}

    async def search(self, embedding, limit, min_similarity):
        return self.results.pop(0) if self.results else []

    async def content_hash(self, file_name):
        doc = self.stored.get(file_name)
        return doc[0].content_hash if doc else None

    async def replace_document(self, document, chunks):
        self.stored[document.file_name] = (document, chunks)

    async def delete_except(self, file_names):
        keep = set(file_names)
        gone = [n for n in self.stored if n not in keep]
        for n in gone:
            del self.stored[n]
        return len(gone)


def tool_call(query, id_="call_1"):
    return SimpleNamespace(id=id_, type="function", function=SimpleNamespace(
        name="search_medicine_documents", arguments=json.dumps({"query": query})))


def message(content=None, *calls):
    return SimpleNamespace(content=content, tool_calls=list(calls) or None)


class FakeGroq:
    """Returns the scripted messages in order and records each request."""

    def __init__(self, *messages):
        self.messages = list(messages)
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, **kwargs):
        # Copy: the assistant appends to the same list afterwards.
        self.requests.append({**kwargs, "messages": list(kwargs["messages"])})
        return SimpleNamespace(choices=[SimpleNamespace(message=self.messages.pop(0))])


def assistant(client, knowledge, embedder=None, max_searches=4):
    return GroqMedicineAssistant(
        client=client, knowledge=knowledge, embedder=embedder or FakeEmbedder(),
        model="openai/gpt-oss-120b", max_searches=max_searches,
        search_results=5, min_similarity=0.6,
    )


def test_searches_then_answers_with_cited_sources():
    swelling, headache = passage("Swollen ankles."), passage("Headache.")
    embedder = FakeEmbedder()
    client = FakeGroq(
        message(None, tool_call("amlodipine side effects")),
        message("It can cause swollen ankles [1]."),
    )

    answer = run(assistant(client, FakeKnowledge([[swelling, headache]]), embedder)
                 .answer("Side effects of Amlodac?", [], "en"))

    assert answer.text == "It can cause swollen ankles [1]."
    assert [(s.number, s.passage) for s in answer.sources] == [(1, swelling)]
    assert embedder.queries == ["amlodipine side effects"]
    # The tool result numbers the passages and names the document.
    tool_msg = client.requests[1]["messages"][-1]
    assert tool_msg["role"] == "tool" and tool_msg["tool_call_id"] == "call_1"
    assert "[1] Amlodipine (NHS) > Side effects\nSwollen ankles." in tool_msg["content"]
    assert "[2] Amlodipine (NHS) > Side effects\nHeadache." in tool_msg["content"]


def test_same_passage_found_twice_keeps_its_number():
    shared = passage("Shared text.")
    client = FakeGroq(
        message(None, tool_call("a", "c1")),
        message(None, tool_call("b", "c2")),
        message("See [1] and [2]."),
    )
    answer = run(assistant(client, FakeKnowledge([[shared], [passage("Other."), shared]]))
                 .answer("q", [], "en"))
    assert [s.number for s in answer.sources] == [1, 2]
    second = client.requests[2]["messages"][-1]["content"]
    assert second.startswith("[2] ") and "[1] Amlodipine" in second


def test_no_results_and_no_citation_means_not_from_documents():
    client = FakeGroq(message(None, tool_call("unknownium")),
                      message("The trusted documents do not cover this."))
    answer = run(assistant(client, FakeKnowledge([[]])).answer("q", [], "en"))
    assert client.requests[1]["messages"][-1]["content"] == NO_RESULTS
    assert not answer.answered_from_documents
    assert answer.not_covered  # a health question with no answer: see a pharmacist


def test_greeting_without_search_is_not_flagged_as_not_covered():
    client = FakeGroq(message("Hello! Ask me about medicines, health or the app."))
    answer = run(assistant(client, FakeKnowledge([])).answer("hi", [], "en"))
    assert not answer.sources and not answer.not_covered


def test_app_question_not_found_is_not_flagged_as_not_covered():
    client = FakeGroq(message(None, tool_call("MediSathi export data")),
                      message("I could not find that in the app guide."))
    answer = run(assistant(client, FakeKnowledge([[]])).answer("export?", [], "en"))
    assert not answer.not_covered


def test_cited_answer_is_not_flagged_as_not_covered():
    client = FakeGroq(message(None, tool_call("BMI ranges")), message("25 to 29.9 [1]."))
    answer = run(assistant(client, FakeKnowledge([[passage("BMI.")]])).answer("bmi", [], "en"))
    assert answer.sources and not answer.not_covered


def test_last_round_forbids_more_searches():
    client = FakeGroq(message(None, tool_call("a")), message("Answer."))
    run(assistant(client, FakeKnowledge([[passage("x")]]), max_searches=1).answer("q", [], "en"))
    assert [r["tool_choice"] for r in client.requests] == ["auto", "none"]


def test_history_starts_with_user_and_loses_old_citations():
    client = FakeGroq(message("Ok."))
    history = [
        ChatTurn("assistant", "Hello!"),
        ChatTurn("user", "Uses of paracetamol?"),
        ChatTurn("assistant", "Pain and fever [1]."),
    ]
    run(assistant(client, FakeKnowledge([])).answer("And for children?", history, "en"))
    assert client.requests[0]["messages"][1:] == [
        {"role": "user", "content": "Uses of paracetamol?"},
        {"role": "assistant", "content": "Pain and fever."},
        {"role": "user", "content": "And for children?"},
    ]


class Unavailable:
    async def answer(self, question, history, language):
        raise AssistantUnavailableError("down")


class Answers:
    async def answer(self, question, history, language):
        return AssistantAnswer(text="from groq")


def test_fallback_uses_the_next_assistant_when_the_first_is_down():
    both = FallbackMedicineAssistant([("Gemini", Unavailable()), ("Groq", Answers())])
    assert run(both.answer("q", [], "en")).text == "from groq"
    with pytest.raises(AssistantUnavailableError):
        run(FallbackMedicineAssistant([("Gemini", Unavailable())]).answer("q", [], "en"))


class FakeAssistant:
    def __init__(self, answer):
        self.answer_value = answer
        self.calls = 0

    async def answer(self, question, history, language):
        self.calls += 1
        return self.answer_value


class FakeUsage:
    def __init__(self, count):
        self.count = count
        self.recorded = []

    async def count_since(self, user_id, since):
        return self.count

    async def record(self, user_id, answered_from_documents):
        self.recorded.append(answered_from_documents)


def test_daily_limit_blocks_before_calling_the_model():
    fake = FakeAssistant(AssistantAnswer(text="x"))
    use_case = AskMedicineQuestionUseCase(fake, FakeUsage(count=30), daily_limit=30)
    with pytest.raises(DailyLimitReachedError):
        run(use_case.execute(uuid4(), "q?", [], "en"))
    assert fake.calls == 0


def test_answered_question_is_counted():
    usage = FakeUsage(count=0)
    use_case = AskMedicineQuestionUseCase(FakeAssistant(AssistantAnswer(text="x")), usage, 30)
    run(use_case.execute(uuid4(), "  q?  ", [], "en"))
    assert usage.recorded == [False]


def test_import_skips_unchanged_rejects_bad_and_prunes(tmp_path):
    (tmp_path / "good.md").write_text(
        "---\ntitle: Good\npublisher: P\nsource: https://s\n---\n## Uses\nPain.", encoding="utf-8")
    (tmp_path / "bad.md").write_text("## No header\ntext", encoding="utf-8")
    (tmp_path / "_TEMPLATE.md").write_text("ignored", encoding="utf-8")
    knowledge, embedder = FakeKnowledge([]), FakeEmbedder()
    use_case = ImportMedicineDocumentsUseCase(knowledge, embedder)

    first = run(use_case.execute(tmp_path))
    assert first.imported == ["good.md"] and first.chunks == 1
    assert [r.split(":")[0] for r in first.rejected] == ["bad.md"]
    assert embedder.passages == ["Good\nUses\nPain."]       # title and heading embedded too

    assert run(use_case.execute(tmp_path)).unchanged == ["good.md"]

    (tmp_path / "good.md").unlink()
    assert run(use_case.execute(tmp_path, prune=True)).deleted == 1
