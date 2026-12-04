import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from ai_adapter import GigaChatAi
from ai_adapter.gigachat import GigaChatTransport, open_gigachat
from backend.anchors import generate_and_verify
from backend.app import create_app
from shared.models import GenerationRequest
from test_adapter import RecordedTransport, fixture


def test_invalid_adapter_output_is_preserved_for_repair():
    exported = fixture('generation-validation-repair')
    responses = [call['response'] for call in exported['agent_calls']]
    transport = RecordedTransport(*responses)
    result = asyncio.run(generate_and_verify(GenerationRequest.model_validate(exported['request']), ai=GigaChatAi(transport)))
    assert result.status == 'verified'
    repair = transport.calls[1][2]['repair']
    assert json.loads(repair['previous_raw_output']) == responses[0]
    assert repair['validation_errors'][0]['path'] == '/terms/amount_minor'
    assert repair['verification'] is repair['critique'] is None


def test_raw_output_is_bounded():
    from ai_adapter.errors import InvalidAiResponse
    from shared.models import AiComposeResult
    from pydantic import ValidationError
    try:
        AiComposeResult.model_validate({})
    except ValidationError as error:
        wrapped = InvalidAiResponse(error, 'x'*10000)
    assert len(wrapped.raw_output) == 4000
    assert 'x'*100 not in str(wrapped)


def test_transport_uses_installed_sdk_models():
    pytest.importorskip('gigachat')
    create = AsyncMock(return_value=SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok":true}'))]))
    transport = GigaChatTransport(SimpleNamespace(achat=create))
    assert asyncio.run(transport.complete(role='compose', system='rules', user='input')) == '{"ok":true}'
    from gigachat.models import Chat
    request=create.call_args.args[0]
    assert isinstance(request, Chat)
    assert [(message.role,message.content) for message in request.messages]==[('system','rules'),('user','input')]


def test_gigachat_configuration_and_lifespan(monkeypatch, tmp_path):
    import ai_adapter
    complete = fixture('interview-complete')['response']
    reply = {key:value for key,value in complete.items() if key != 'session_id'}
    reply={key:reply[key] for key in ('template','terms','assistant_message')}
    reply['amount_kind']='total'
    responses = [call['response'] for call in fixture('generation-validation-repair')['agent_calls']]
    transport = RecordedTransport(reply, *responses)
    closed = []
    @asynccontextmanager
    async def fake_transport():
        try: yield transport
        finally: closed.append(True)
    monkeypatch.setattr(ai_adapter, 'open_gigachat', fake_transport)
    monkeypatch.setenv('AI_PROVIDER', 'gigachat')
    monkeypatch.setenv('GIGACHAT_MODEL', 'test-model')
    url = 'sqlite:///' + str(tmp_path/'runtime.db')
    cfg = Config(str(Path(__file__).resolve().parents[2]/'alembic.ini'))
    cfg.attributes['database_url'] = url
    command.upgrade(cfg, 'head')
    with TestClient(create_app(url)) as client:
        health = client.get('/health').json()['data']
        assert health['ai_provider'] == 'gigachat'
        assert health['ai_model'] == 'test-model'
        assert isinstance(client.app.state.ai, GigaChatAi)
        from uuid import uuid4
        def post(path, body):
            response = client.post('/api/v1'+path, json=body, headers={'Idempotency-Key':str(uuid4()), 'Origin':'http://127.0.0.1:5173'})
            assert response.status_code < 400, response.text
            return response.json()['data']
        post('/auth/register', {'login':'buyer','password':'test-password','full_name':'Петров Пётр'})
        post('/auth/register', {'login':'seller','password':'test-password','full_name':'Петров Пётр'})
        deal = post('/deals', {'template':'sale','description':'Продать ноутбук за 45 тысяч'})
        result = post(f"/deals/{deal['deal_id']}/messages", {'message_id':'initial','expected_version':1,'text':'Продать ноутбук за 45 тысяч, подтверждение до 15 декабря 2026 в 13:00 UTC'})
        assert result['ready_for_generation']
        assert transport.calls[0][2]['execution_context']['initial_time'] == '2026-12-01T00:00:00Z'
        assert 'старт аренды' in transport.calls[0][2]['execution_constraints']
        result = post(f"/deals/{deal['deal_id']}/prepare", {'recipient_login':'buyer','expected_version':1,'initial_time':'2026-12-01T00:00:00Z','confirmed_amounts':{'amount_minor':4500000},'accept_escrow':True})
        assert result['status'] == 'verified'
        assert result['attempts'] == 1
        assert transport.calls[2][2]['repair']['previous_raw_output']
        assert [call[0] for call in transport.calls] == ['interview','compose','compose','critique']
        interview, first_compose, repaired_compose, critic = transport.calls
        assert 'history' in interview[2] and 'draft' in interview[2]
        assert set(first_compose[2]) == {'deal_spec','repair','reference_context'}
        assert set(repaired_compose[2]) == {'deal_spec','repair','reference_context'}
        assert set(critic[2]) == {'deal_spec','contract','verification','reference_context'}
        assert 'history' not in critic[2] and 'repair' not in critic[2]
        from ai_adapter.retrieval import KnowledgeBase
        knowledge=KnowledgeBase()
        for role, system, sent in transport.calls:
            allowed={chunk.id for chunk in knowledge._chunks[role]}
            assert {chunk['id'] for chunk in sent['reference_context']['chunks']} <= allowed
            assert client.app.state.ai._prompts[role] in system
            assert all(client.app.state.ai._prompts[other] not in system for other in ('interview','compose','critique') if other!=role)
    assert closed == [True]


def test_missing_credentials_fail_explicitly(monkeypatch):
    pytest.importorskip('gigachat')
    monkeypatch.delenv('GIGACHAT_CREDENTIALS', raising=False)
    async def run():
        async with open_gigachat(): pass
    with pytest.raises(RuntimeError, match='GIGACHAT_CREDENTIALS'):
        asyncio.run(run())



def test_interview_model_can_be_selected_without_changing_composer(monkeypatch):
    monkeypatch.setenv('GIGACHAT_INTERVIEW_MODEL','GigaChat-2-Pro')
    create=AsyncMock(return_value=SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{}'))]))
    transport=GigaChatTransport(SimpleNamespace(achat=create))
    asyncio.run(transport.complete(role='interview',system='rules',user='input'))
    assert create.call_args.args[0].model=='GigaChat-2-Pro'
    asyncio.run(transport.complete(role='compose',system='rules',user='input'))
    assert create.call_args.args[0].model is None


def test_interview_transport_requests_schema_without_forcing_unknown_terms():
    create=AsyncMock(return_value=SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{}'))]))
    transport=GigaChatTransport(SimpleNamespace(achat=create))
    schema={'type':'object','properties':{'terms':{'type':'object','properties':{}}},'required':['terms']}
    asyncio.run(transport.complete_structured(role='interview',system='rules',user='input',schema=schema))
    request=create.call_args.args[0]
    serialized=request.model_dump(mode='json',by_alias=True)
    assert serialized['response_format']=={'type':'json_schema','schema':schema,'strict':True}
    assert request.max_tokens==2048
    asyncio.run(transport.complete(role='compose',system='rules',user='input'))
    assert create.call_args.args[0].response_format is None


def test_provider_calls_are_serialized_across_roles():
    class Client:
        active=0;maximum=0
        async def achat(self,request):
            self.active+=1;self.maximum=max(self.maximum,self.active)
            try:
                await asyncio.sleep(.001)
                return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{}'))])
            finally:self.active-=1
    async def run():
        client=Client();transport=GigaChatTransport(client)
        await asyncio.gather(*(transport.complete(role=role,system='rules',user='input') for role in ['interview','compose','critique']*2))
        assert client.maximum==1
    asyncio.run(run())


def test_rate_limit_retry_is_bounded_and_does_not_change_input(monkeypatch):
    import ai_adapter.gigachat as module
    from gigachat.exceptions import RateLimitError
    sleep=AsyncMock()
    monkeypatch.setattr(module,'asyncio',SimpleNamespace(Lock=asyncio.Lock,sleep=sleep))
    reply=SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{}'))])
    limited=RateLimitError('https://provider.test',429,b'Too many requests',None)
    create=AsyncMock(side_effect=[limited,limited,reply])
    transport=GigaChatTransport(SimpleNamespace(achat=create))
    assert asyncio.run(transport.complete(role='interview',system='rules',user='unchanged'))=='{}'
    assert create.await_count==3 and sleep.await_count==2
    assert all(call.args[0].messages[-1].content=='unchanged' for call in create.await_args_list)
    create=AsyncMock(side_effect=limited)
    with pytest.raises(RateLimitError):asyncio.run(GigaChatTransport(SimpleNamespace(achat=create)).complete(role='interview',system='rules',user='input'))
    assert create.await_count==4
