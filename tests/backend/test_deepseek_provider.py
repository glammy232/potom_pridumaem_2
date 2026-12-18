from contextlib import asynccontextmanager
import asyncio,json
from fastapi.testclient import TestClient
from backend.app import create_app
from ai_adapter.deepseek import DeepSeekInterview


def test_all_roles_use_only_deepseek(database_url,monkeypatch):
    class Transport:
        model='test-deepseek'
    transport=Transport()
    @asynccontextmanager
    async def deepseek():yield transport
    def forbidden():raise AssertionError('GigaChat must not be opened')
    monkeypatch.setenv('AI_PROVIDER','deepseek')
    monkeypatch.setattr('ai_adapter.deepseek.open_deepseek',deepseek)
    monkeypatch.setattr('ai_adapter.open_gigachat',forbidden)
    app=create_app(database_url)
    with TestClient(app) as c:
        assert app.state.ai._transport is transport
        assert app.state.ai._interview_transport is transport
        assert app.state.home_review_transport is transport
        assert app.state.chat_extractor.extractor._transport is transport
        health=c.get('/health').json()['data']
        assert health['ai_runtime_provider']=='deepseek'
        for key in ('ai_model','ai_interview_model','ai_compose_model','ai_critic_model','ai_extraction_model'):
            assert health[key]=='test-deepseek'
        assert health['ai_provider_legacy_compat'] is True


def test_deepseek_transport_accepts_all_agent_roles():
    calls=[]
    class Response:
        status=200
        async def __aenter__(self):return self
        async def __aexit__(self,*args):pass
        async def json(self):return dict(choices=[dict(finish_reason='stop',message=dict(content='{"ok":true}'))])
    class Session:
        def post(self,url,**kwargs):calls.append(kwargs['json']);return Response()
    transport=DeepSeekInterview(Session(),'test-deepseek')
    async def check():
        for role in ('interview','extraction','compose','critique'):
            assert json.loads(await transport.complete(role=role,system='Верни ответ по схеме.',user='test'))=={'ok':True}
    asyncio.run(check())
    assert len(calls)==4 and all(p['model']=='test-deepseek' for p in calls)
    assert all(p['thinking']=={'type':'disabled'} for p in calls)
    assert all('json' in p['messages'][0]['content'].casefold() for p in calls)
