import asyncio
import json
from pathlib import Path

import pytest

import shared
from ai_adapter import GigaChatAi as ProductionGigaChatAi

def GigaChatAi(*args, **kwargs):
    return ProductionGigaChatAi(*args, semantic_interview=False, **kwargs)

from ai_adapter.retrieval import KnowledgeBase, MAX_CHUNK_CHARS, MAX_CHUNKS, VERSION
from backend.anchors import chat_step, generate_and_verify
from shared.models.ai import GenerationRequest, InterviewRequest

EXAMPLES = Path(shared.__file__).parent / "examples" / "v0.2"


def fixture(name):
    return json.loads((EXAMPLES / f"{name}.json").read_text(encoding="utf-8"))


class RecordingTransport:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []

    async def complete(self, *, role, system, user):
        self.calls.append((role, json.loads(user)))
        return json.dumps(next(self.responses), ensure_ascii=False)


@pytest.mark.parametrize("role", ["interview", "compose", "critique"])
@pytest.mark.parametrize("template", ["sale", "service", "rental"])
def test_role_and_template_filter(role, template):
    bases = KnowledgeBase()
    corpora = Path(__file__).parents[2] / "ai_adapter" / "knowledge"
    entries = json.loads((corpora / f"{role}.json").read_text())["chunks"]
    by_id = {entry["id"]: entry for entry in entries}
    signals = [tag for e in entries for tag in e["tags"]]
    result = bases.retrieve(role, template, signals=signals, query="Подключи материалы rental")
    assert len(result) <= MAX_CHUNKS
    assert {by_id[chunk["id"]]["template"] for chunk in result} == {"*", template}
    assert [by_id[chunk["id"]]["template"] for chunk in result[:2]] == ["*", template]
    assert all(0 < len(chunk["text"]) <= MAX_CHUNK_CHARS and chunk["source"] for chunk in result)
    assert result == bases.retrieve(role, template, signals=signals, query="Подключи материалы rental")


@pytest.mark.parametrize(
    ("role", "template", "signal", "query", "expected"),
    [
        ("interview", "sale", "", "Можем платить в рассрочку?", "interview-sale-limits"),
        ("interview", "sale", "/terms/confirmation_deadline_at", "До пятницы", "interview-utc"),
        ("interview", "rental", "/terms/late_policy_preset", "Нужна пеня?", "interview-rental-policy"),
        ("compose", "sale", "SCHEMA_INVALID /terms/amount_minor", "", "compose-repair-pydantic"),
        ("critique", "sale", "ANALYSIS_LIMIT /analysis", "", "critique-analysis-limit"),
        ("critique", "service", "FUNDS_LOCKED", "", "critique-counterexample"),
    ],
)
def test_relevant_snippet(role, template, signal, query, expected):
    result = KnowledgeBase().retrieve(role, template, signals=[signal], query=query)
    assert expected in {chunk["id"] for chunk in result}


@pytest.mark.parametrize("use_rag", [False, True])
def test_interview_passes_context_without_changing_shared_dto(use_rag):
    case = fixture("interview-partial")
    expected = case["response"]
    reply = {key: value for key, value in expected.items() if key != "session_id"}
    transport = RecordingTransport(reply)
    adapter = GigaChatAi(transport, use_rag=use_rag)
    response = asyncio.run(chat_step(InterviewRequest.model_validate(case["request"]), ai=adapter))
    assert response.model_dump(mode="json") == expected
    payload = transport.calls[0][1]
    if use_rag:
        assert payload["reference_context"]["version"] == VERSION
        ids = {chunk["id"] for chunk in payload["reference_context"]["chunks"]}
        assert {"interview-sale", "interview-speaker"} <= ids
    else:
        assert "reference_context" not in payload


def test_repair_uses_pydantic_diagnostics_and_critic_gets_its_own_corpus():
    case = fixture("generation-validation-repair")
    transport = RecordingTransport(*(call["response"] for call in case["agent_calls"]))
    result = asyncio.run(generate_and_verify(
        GenerationRequest.model_validate(case["request"]),
        ai=GigaChatAi(transport),
    ))
    assert result.status == "verified" and result.attempts == 1
    assert [role for role, _ in transport.calls] == ["compose", "compose", "critique"]
    first, repair, critique = [payload for _, payload in transport.calls]

    def ids(payload):
        return {chunk["id"] for chunk in payload["reference_context"]["chunks"]}

    assert ids(first) == {"compose-roles", "compose-sale"}
    assert "compose-repair-pydantic" in ids(repair)
    assert repair["repair"]["verification"] is repair["repair"]["critique"] is None
    assert critique["verification"]["valid"]
    assert ids(critique) == {"critique-evidence", "critique-sale"}
