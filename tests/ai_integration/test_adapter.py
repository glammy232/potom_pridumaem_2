"""Run the AI adapter through the actual SA-001 Backend anchors with fixtures."""

import asyncio
import json
from collections import deque
from pathlib import Path

import pytest

import shared
from ai_adapter import GigaChatAi as ProductionGigaChatAi

def GigaChatAi(*args, **kwargs):
    return ProductionGigaChatAi(*args, semantic_interview=False, **kwargs)

from backend.anchors import chat_step, generate_and_verify
from shared.models.ai import AiInterviewResult, GenerationRequest, InterviewRequest, RepairContext

EXAMPLES = Path(shared.__file__).parent / "examples" / "v0.2"


def fixture(name):
    return json.loads((EXAMPLES / f"{name}.json").read_text(encoding="utf-8"))


class RecordedTransport:
    def __init__(self, *responses):
        self.responses = deque(responses)
        self.calls = []

    async def complete(self, *, role, system, user):
        self.calls.append((role, system, json.loads(user)))
        return json.dumps(self.responses.popleft(), ensure_ascii=False)


@pytest.mark.parametrize("name", ["interview-partial", "interview-complete", "interview-conflict"])
def test_interview_matches_exported_response(name):
    data = fixture(name)
    request = InterviewRequest.model_validate(data["request"])
    expected = data["response"]
    reply = {key: value for key, value in expected.items() if key != "session_id"}
    transport = RecordedTransport(reply)
    adapter = GigaChatAi(transport, model_name="offline-fixtures")
    actual = asyncio.run(chat_step(request, ai=adapter))
    assert actual.model_dump(mode="json") == expected
    [(role, system, payload)] = transport.calls
    assert role == "interview"
    assert '"conflicting_fields"' in system
    assert payload["history"][-1] == {"role": "user", "content": request.user_message}
    assert payload["draft"]["conflicting_fields"] == data["request"]["conflicting_fields"]
    assert "session_id" not in payload["draft"] and "contract_id" not in payload["draft"]


def test_interview_keeps_conflicts_until_explicit_correction():
    data = fixture("interview-conflict")
    expected = data["response"]
    original = InterviewRequest.model_validate(data["request"])
    request = original.model_copy(update={
        "terms": expected["terms"],
        "conflicting_fields": AiInterviewResult.model_validate({
            key: value for key, value in expected.items() if key != "session_id"
        }).conflicting_fields,
        "user_message": "Итоговая цена точно 40 000 рублей.",
    })
    reply = {
        "template": "sale",
        "terms": {**expected["terms"], "amount_minor": 4000000},
        "missing_fields": [],
        "conflicting_fields": [],
        "ready_for_generation": True,
        "assistant_message": "Записал окончательную цену 40 000 ₽.",
    }
    transport = RecordedTransport(reply)
    actual = asyncio.run(chat_step(request, ai=GigaChatAi(transport)))
    assert transport.calls[0][2]["draft"]["conflicting_fields"] == expected["conflicting_fields"]
    assert actual.ready_for_generation and actual.conflicting_fields == []


@pytest.mark.parametrize(
    ("name", "expected_status", "attempts", "roles"),
    [
        ("generation", "verified", 0, ["compose", "critique"]),
        ("generation-validation-repair", "verified", 1, ["compose", "compose", "critique"]),
        ("generation-schema-rejected", "rejected", 2, ["compose", "compose", "compose"]),
    ],
)
def test_generation_uses_real_backend_and_current_repair(
    name, expected_status, attempts, roles
):
    exported = fixture(name)
    request = GenerationRequest.model_validate(exported["request"])
    if "agent_calls" in exported:
        responses = [call["response"] for call in exported["agent_calls"]]
    else:
        responses = [fixture("compose")["response"], exported["response"]["critique"]]
    transport = RecordedTransport(*responses)
    result = asyncio.run(generate_and_verify(request, ai=GigaChatAi(transport)))
    assert result.status == expected_status
    assert result.attempts == attempts
    assert [role for role, _, _ in transport.calls] == roles
    assert transport.calls[0][2]["repair"] is None
    assert all(call[2]["deal_spec"] == exported["request"]["deal_spec"] for call in transport.calls)
    assert not transport.responses
    for attempt in range(1, attempts + 1):
        repair = RepairContext.model_validate(transport.calls[attempt][2]["repair"])
        assert repair.attempt == attempt
        assert repair.previous_draft is repair.verification is repair.critique is None
        assert repair.validation_errors[0].code == "SCHEMA_INVALID"
        assert repair.validation_errors[0].path == "/terms/amount_minor"
    if expected_status == "verified":
        assert result.contract.dsl.terms.amount_minor == 4500000
        assert result.verification.valid
        assert transport.calls[-1][2]["verification"]["valid"]
        assert transport.calls[-1][2]["contract"]["dsl"]["terms"]["amount_minor"] == 4500000
    else:
        assert result.contract is None and result.verification is None
        assert result.critique.status == "not_run"


def test_compose_receives_exported_repair_context_losslessly():
    data = fixture("generation-validation-repair")["agent_calls"][1]
    request = GenerationRequest.model_validate(fixture("generation-validation-repair")["request"])
    repair = RepairContext.model_validate(data["request"]["repair"])
    transport = RecordedTransport(data["response"])
    result = asyncio.run(GigaChatAi(transport).compose(request.deal_spec, repair=repair))
    assert transport.calls[0][2]["repair"] == repair.model_dump(mode="json")
    assert transport.calls[0][2]["repair"]["previous_raw_output"] == data["request"]["repair"]["previous_raw_output"]
    assert result.terms["amount_minor"] == 4500000


def test_backend_baseline_does_not_call_critic_or_retry():
    exported = fixture("generation-schema-rejected")
    request = GenerationRequest.model_validate(exported["request"]).model_copy(update={"mode": "baseline"})
    transport = RecordedTransport(exported["agent_calls"][0]["response"])
    result = asyncio.run(generate_and_verify(request, ai=GigaChatAi(transport)))
    assert result.status == "rejected" and result.attempts == 0
    assert [call[0] for call in transport.calls] == ["compose"]


def test_interview_derives_completeness_when_model_lists_wrong_missing_fields():
    reply = {'template':'rental','terms':{'subject':'Квартира на пять месяцев'},'missing_fields':['/terms/subject'],'conflicting_fields':[], 'ready_for_generation':True,'assistant_message':'Уточните даты, цену и залог.'}
    request = InterviewRequest(session_id='s',contract_id='c',message_id='m',template='rental',user_message='хочу сдать квартиру на 5 месяцев')
    result=asyncio.run(chat_step(request,ai=GigaChatAi(RecordedTransport(reply))))
    assert not result.ready_for_generation
    assert '/terms/subject' not in result.missing_fields
    assert '/terms/monthly_amount_minor' in result.missing_fields
    assert result.terms == reply['terms']


def test_interview_accepts_only_complete_json_fence_and_derives_missing():
    exported = fixture('interview-partial')
    reply={key:value for key,value in exported['response'].items() if key != 'session_id'}
    class FencedTransport:
        async def complete(self, **kwargs):
            return '```json\n'+json.dumps(reply)+'\n```'
    result=asyncio.run(chat_step(InterviewRequest.model_validate(exported['request']),ai=GigaChatAi(FencedTransport())))
    assert result.model_dump(mode='json') == exported['response']


def test_interviewer_repairs_invalid_response_once_without_changing_user_history():
    exported=fixture('interview-partial')
    reply={key:value for key,value in exported['response'].items() if key != 'session_id'}
    transport=RecordedTransport('Ответ не в формате DTO',reply)
    result=asyncio.run(chat_step(InterviewRequest.model_validate(exported['request']),ai=GigaChatAi(transport)))
    assert result.model_dump(mode='json') == exported['response']
    assert len(transport.calls)==2
    assert transport.calls[0][2]['history']==transport.calls[1][2]['history']
    assert transport.calls[1][2]['format_repair']['validation_errors']


def test_interview_prompt_contains_typed_partial_terms_for_current_template():
    reply = {'template':'rental','terms':{'subject':'Квартира'},'missing_fields':[], 'conflicting_fields':[], 'ready_for_generation':False,'assistant_message':'Уточните цену и даты.'}
    request=InterviewRequest(session_id='s',contract_id='c',message_id='m',template='rental',user_message='Сдам квартиру')
    transport=RecordedTransport(reply)
    asyncio.run(chat_step(request,ai=GigaChatAi(transport)))
    schema=json.loads(transport.calls[0][1].rsplit('\n',1)[-1])
    terms=schema['properties']['terms']
    assert terms['additionalProperties'] is False
    assert 'required' not in terms
    assert terms['properties']['monthly_amount_minor']['type']=='integer'
    assert 'amount_minor' not in terms['properties']
    assert terms['properties']['starts_at']['format']=='date-time'
    assert schema['properties']['template']['const']=='rental'


def test_rental_wrong_price_field_is_repaired_against_typed_schema():
    reply = {'template':'rental','terms':{'subject':'Квартира','amount_minor':3000000},'missing_fields':[], 'conflicting_fields':[], 'ready_for_generation':False,'assistant_message':'Уточните даты.'}
    fixed={**reply,'terms':{'subject':'Квартира','monthly_amount_minor':3000000}}
    transport=RecordedTransport(reply,fixed)
    request=InterviewRequest(session_id='s',contract_id='c',message_id='m',template='rental',user_message='Сдам квартиру за 30000 рублей в месяц')
    result=asyncio.run(chat_step(request,ai=GigaChatAi(transport)))
    assert result.terms['monthly_amount_minor']==3000000
    assert transport.calls[1][2]['format_repair']['validation_errors'][0]['path']=='/terms/amount_minor'


def test_unknown_empty_interview_fields_are_missing_not_fabricated_values():
    reply={'template':'service','terms':{'subject':'Укладка плитки','acceptance_criteria':[],'acceptance_deadline_at':None},'missing_fields':[],'conflicting_fields':[],'ready_for_generation':False,'assistant_message':'Какая полная стоимость?'}
    transport=RecordedTransport(reply)
    request=InterviewRequest(session_id='s',contract_id='c',message_id='m',template='service',user_message='Уложу плитку')
    result=asyncio.run(chat_step(request,ai=GigaChatAi(transport)))
    assert result.terms=={'subject':'Укладка плитки'}
    assert '/terms/acceptance_criteria' in result.missing_fields
    assert len(transport.calls)==1
