import json
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from backend.app import create_app
from backend import home_review as hr
from backend.ai_adapter import FixtureAi
from test_api import post, register, login, ORIGIN
from conftest import ROOT


@pytest.fixture
def home(database_url,monkeypatch):
    monkeypatch.setenv('HOME_PROPOSAL_REVIEW','1')
    app=create_app(database_url)
    async def passed(*args):return dict(issue=None)
    app.state.home_reviewer=passed
    with TestClient(app,headers=ORIGIN) as c:
        register(c,'homeowner');register(c,'homeother');login(c,'homeowner')
        yield c,app


def create(c,text='Хочу монтаж двух версий ролика за 30000 ₽. Выплата только после приёмки обеих версий.'):
    r=post(c,'/deals',dict(template='service',description=text,creator_role='payer',timezone='UTC'))
    assert r.status_code==201,r.text
    return r.json()['data']['deal_id']


def terms():
    return dict(subject='Монтаж ролика',amount_minor=3000000,acceptance_criteria=['Горизонтальная версия принята'],acceptance_deadline_at='2027-02-01T13:00:00Z')


def message(c,id,text=None,mid=None):
    version=c.get('/api/v1/deals/'+id).json()['data']['version']
    return post(c,f'/deals/{id}/messages',dict(message_id=mid or str(uuid4()),text=text or json.dumps(dict(terms=terms())),expected_version=version))


def get(c,id):return c.get('/api/v1/deals/'+id).json()['data']


def prepare(c,id,amount=3000000):
    return post(c,f'/deals/{id}/prepare',dict(expected_version=get(c,id)['version'],recipient_login='homeother',
        confirmed_amounts=dict(amount_minor=amount),accept_escrow=True,initial_time='2026-12-01T00:00:00Z',mode='baseline'))


def question(dialogue):
    fragment=hr.spans(dialogue)[-1]
    return dict(issue=dict(field='acceptance_criteria',reason='missing',message_ids=[fragment['message_id']],
        source_span_ids=[fragment['id']],question='Требуется приёмка обеих версий?'))


def test_normal_home_uses_existing_interview_and_prepare(home):
    c,app=home;id=create(c)
    assert message(c,id).json()['data']['ready_for_generation']
    d=get(c,id)
    assert d['home_review']['status']=='passed' and d['home_request_sources'][0]['content']==d['description']
    assert prepare(c,id).json()['data']['status']=='verified'


def test_question_blocks_summary_then_answer_reuses_draft(home):
    c,app=home;id=create(c)
    async def review(d,*args):return question(d)
    app.state.home_reviewer=review
    r=message(c,id).json()['data'];d=get(c,id)
    assert not r['ready_for_generation'] and d['home_review']['status']=='question'
    assert 'В исходном запросе:' in d['messages'][-1]['content']
    assert d['terms']==terms() and d['contract'] is None
    assert prepare(c,id).status_code==409
    async def passed(*args):return dict(issue=None)
    app.state.home_reviewer=passed
    r=message(c,id,json.dumps(dict(terms=dict(acceptance_criteria=['Обе версии приняты']))))
    assert r.json()['data']['ready_for_generation']
    assert get(c,id)['deal_id']==id and get(c,id)['home_review']['status']=='passed'


def test_model_error_preserves_draft_and_existing_retry(home):
    c,app=home;id=create(c)
    async def error(*args):raise RuntimeError('unavailable')
    app.state.home_reviewer=error
    assert not message(c,id).json()['data']['ready_for_generation']
    d=get(c,id)
    assert d['terms']==terms() and d['home_review']['status']=='error'
    assert d['interview_recovery']=='unavailable' and 'busy_token' not in d


@pytest.mark.parametrize('change',['amount','source','version','address','timezone'])
def test_prepare_refuses_stale_review(home,change):
    c,app=home;id=create(c);message(c,id)
    with app.state.store.transaction() as db:
        d=app.state.store.get(db,'deal:'+id)
        if change=='amount':d['terms']['amount_minor']=3100000
        if change=='source':hr.append_source(d,'later','Изменён исходный запрос')
        if change=='version':d['version']+=1
        if change=='address':d['property_address']='Учебный адрес, дом 1'
        if change=='timezone':d['timezone']='Asia/Yekaterinburg'
        app.state.service.save(db,d)
    assert prepare(c,id,3100000 if change=='amount' else 3000000).json()['error']['code']=='HOME_REVIEW_REQUIRED'
    assert get(c,id)['contract'] is None


def test_confirmed_amount_cannot_bypass_review(home):
    c,app=home;id=create(c);message(c,id)
    assert prepare(c,id,4000000).json()['error']['code']=='HOME_REVIEW_REQUIRED'


def test_sources_changed_during_review_do_not_pass(home):
    c,app=home;id=create(c)
    async def changed(*args):
        with app.state.store.transaction() as db:
            d=app.state.store.get(db,'deal:'+id);hr.append_source(d,'race','Изменение во время проверки')
            app.state.service.save(db,d)
        return dict(issue=None)
    app.state.home_reviewer=changed
    assert not message(c,id).json()['data']['ready_for_generation']
    assert get(c,id)['home_review']['status']=='stale'


def test_sources_changed_during_generation_discard_contract(home,monkeypatch):
    c,app=home;id=create(c);message(c,id)
    original=FixtureAi.compose
    async def compose(self,*args,**kwargs):
        with app.state.store.transaction() as db:
            d=app.state.store.get(db,'deal:'+id);hr.append_source(d,'race','Изменение во время генерации')
            app.state.service.save(db,d)
        return await original(self,*args,**kwargs)
    monkeypatch.setattr(FixtureAi,'compose',compose)
    r=prepare(c,id)
    assert r.json()['data']['status']=='failed'
    d=get(c,id)
    assert d['contract'] is None and not d['approvals']


def test_private_sources_and_owner_rights(home):
    c,app=home;id=create(c);message(c,id)
    login(c,'homeother')
    assert c.get('/api/v1/deals/'+id).status_code in (403,404)
    assert post(c,f'/deals/{id}/messages',dict(message_id=str(uuid4()),text='Попытка чужого ответа',expected_version=1)).status_code in (403,404)


def test_duplicate_message_no_second_review_or_source(home):
    c,app=home;id=create(c);calls=[]
    async def review(*args):calls.append(1);return dict(issue=None)
    app.state.home_reviewer=review
    a=message(c,id,mid='same');b=message(c,id,mid='same')
    assert a.json()['data']==b.json()['data'] and len(calls)==1
    d=get(c,id)
    assert len({s['id'] for s in d['home_request_sources']})==len(d['home_request_sources'])


def test_forged_evidence_is_error(home):
    c,app=home;id=create(c)
    async def invalid(d,*args):
        result=question(d);result['issue']['source_span_ids']=['made-up']
        return result
    app.state.home_reviewer=invalid
    assert not message(c,id).json()['data']['ready_for_generation']
    assert get(c,id)['home_review']['status']=='error'


def test_too_many_sources_are_not_silently_truncated(home):
    c,app=home;id=create(c)
    with app.state.store.transaction() as db:
        d=app.state.store.get(db,'deal:'+id)
        for i in range(41):hr.append_source(d,str(i),'Ответ инициатора')
        app.state.service.save(db,d)
    assert not message(c,id).json()['data']['ready_for_generation']
    assert get(c,id)['home_review']['status']=='error'


def test_marketplace_never_enrolled():
    d=dict(marketplace_conversation_id='chat',home_review_required=True)
    assert not hr.required(d)
    hr.initialize(d,True)
    assert 'home_request_sources' not in d


def test_reversed_dates_formal_gate_without_model(home):
    c,app=home;id=create(c);calls=[]
    async def review(*args):calls.append(1);return dict(issue=None)
    app.state.home_reviewer=review
    value=terms();value['acceptance_deadline_at']='2026-11-01T13:00:00Z'
    assert not message(c,id,json.dumps(dict(terms=value))).json()['data']['ready_for_generation']
    assert not calls and get(c,id)['contract'] is None


def test_manual_edit_automatically_rechecks_same_frontend_contract(home):
    c,app=home;id=create(c);message(c,id);d=get(c,id)
    calls=[]
    async def review(dialogue,*args):calls.append(dialogue);return dict(issue=None)
    app.state.home_reviewer=review
    result=post(c,f'/deals/{id}/terms',dict(expected_version=d['version'],expected_updated_at=d['updated_at'],
        terms=dict(amount_minor=3100000),timezone='UTC'))
    assert result.status_code==200,result.text
    updated=get(c,id)
    assert updated['version']==2 and updated['ready_for_generation']
    assert updated['home_review']['status']=='passed' and len(calls)==1
    assert updated['home_request_sources'][0]['content']==d['description']
    assert any('3100000' in s['content'] for s in updated['home_request_sources'])


def test_revise_resets_review_sources_and_requires_new_review(home):
    c,app=home;id=create(c);message(c,id);d=get(c,id)
    result=post(c,f'/deals/{id}/revise',dict(expected_version=d['version'],description='Новое предложение'))
    assert result.status_code==200,result.text
    updated=get(c,id)
    assert updated['home_review']['status']=='unreviewed'
    assert updated['home_request_sources'][0]['content']=='Новое предложение'
    assert not updated['ready_for_generation']


@pytest.mark.parametrize('texts,expected',[
    (['Цена 15000 рублей.'],{'amount_minor':1500000}),
    (['Цена 15000 рублей.','Подтверждаю 15000 ₽.'],{'amount_minor':1500000}),
    (['Цена 15000 рублей.','Цена 14000 рублей.'],{}),
    (['Цена 15000 рублей и одновременно 14000 рублей.'],{}),
    (['15000 рублей за час.'],{}),
    (['15000 ₽/шт.'],{}),
    (['15000 рублей за квадратный метр.'],{}),
    (['15000 рублей в месяц.'],{}),
    (['Не 15000 рублей.'],{}),
    (['Не согласен на 15000 рублей.'],{}),
    (['15000 рублей не подходят.'],{}),
    (['15000 рублей.','Теперь 15000 евро.'],{}),
    (['Цена не указана.'],{}),
])
def test_backend_owns_only_proven_equal_arithmetic(texts,expected):
    dialogue=hr.ProposalInput(template='service',terms={'amount_minor':1500000},messages=[dict(id=str(i),author='initiator',content=t) for i,t in enumerate(texts)])
    assert hr.numeric_equalities(dialogue)==expected


def test_equal_money_field_is_not_a_critic_candidate():
    import asyncio
    dialogue=hr.ProposalInput(template='service',terms=terms(),messages=[dict(id='request',author='initiator',content='Цена 30000 рублей.')])
    class Capture:
        async def complete(self,**kwargs):
            schema=json.loads(kwargs['system'].split('\n')[-1])
            assert 'amount_minor' not in schema['$defs']['Issue']['properties']['field']['enum']
            assert json.loads(kwargs['user'])['server_context']['backend_owned_equal_fields']==['amount_minor']
            return '{"issue":null}'
    reply,_=asyncio.run(hr.review_model(dialogue,Capture(),{},{}))
    assert reply.issue is None


@pytest.mark.parametrize('remaining_issue',[False,True])
def test_invalid_equal_money_notice_rechecks_other_fields(remaining_issue):
    import asyncio
    dialogue=hr.ProposalInput(template='service',terms=terms(),messages=[dict(id='request',author='initiator',content='Цена 30000 рублей. Требуется приёмка обеих версий.')])
    calls=[]
    class Replies:
        async def complete(self,**kwargs):
            payload=json.loads(kwargs['user']);calls.append(payload)
            issue=dict(field='amount_minor',reason='mismatch',message_ids=['m1'],source_span_ids=['s1'],question='Какую сумму указать?')
            if len(calls)>1:
                if remaining_issue:
                    issue.update(field='acceptance_criteria',source_span_ids=['s2'],question='Включить приёмку обеих версий?')
                else:return '{"issue":null}'
            return json.dumps(dict(issue=issue))
    result,_=asyncio.run(hr.review_model(dialogue,Replies(),{},{}))
    assert len(calls) in (2,3)
    assert calls[1]['backend_validation']['code']=='BACKEND_PROVEN_EQUALITY'
    assert (result.issue is not None)==remaining_issue
    if remaining_issue:assert result.issue.field=='acceptance_criteria'


def test_repeated_invalid_money_notice_is_error_not_pass():
    import asyncio
    dialogue=hr.ProposalInput(template='service',terms=terms(),messages=[dict(id='request',author='initiator',content='Цена 30000 рублей.')])
    class Invalid:
        async def complete(self,**kwargs):
            return json.dumps(dict(issue=dict(field='amount_minor',reason='mismatch',message_ids=['m1'],source_span_ids=['s1'],question='Какую сумму указать?')))
    with pytest.raises(ValueError,match='invalid issue field'):
        asyncio.run(hr.review_model(dialogue,Invalid(),{},{}))


def test_display_projection_is_lossless_and_never_changes_machine_contract():
    original=dict(terms=dict(amount_minor=1500001,deposit_minor=0),payments=[dict(amount_minor=1)],source='Цена 15000 рублей.')
    view=hr.money_view(original)
    assert view['terms']==dict(amount_rub='15000.01',deposit_rub='0.00')
    assert view['payments']==[dict(amount_rub='0.01')]
    assert original['terms']['amount_minor']==1500001 and original['payments'][0]['amount_minor']==1
    assert view['source']==original['source']


def test_json_wrapper_never_accepts_two_candidate_reviews():
    dialogue=hr.ProposalInput(template='service',terms={},messages=[dict(id='r',author='a',content='Запрос')])
    assert hr.validate('```json\n{"issue":null}\n```',dialogue,[],[]).issue is None
    with pytest.raises(ValueError):hr.validate('{"issue":null}\n{"issue":null}',dialogue,[],[])


def test_short_model_ids_map_back_to_exact_private_sources():
    import asyncio
    source='deal-uuid:1:description:0'
    dialogue=hr.ProposalInput(template='service',terms=terms(),messages=[dict(id=source,author='owner-uuid',content='Нужна приёмка обеих версий.')])
    class Reply:
        async def complete(self,**kwargs):
            payload=json.loads(kwargs['user'])
            assert payload['messages'][0]['id']=='m1'
            assert payload['messages'][0]['content']==dialogue.messages[0].content
            assert payload['server_context']['source_spans'][0]['id']=='s1'
            return json.dumps(dict(issue=dict(field='acceptance_criteria',reason='missing',message_ids=['m1'],source_span_ids=['s1'],question='Нужна ли приёмка обеих версий?')))
    result,_=asyncio.run(hr.review_model(dialogue,Reply(),{},{}))
    assert result.issue.message_ids==[source]
    assert result.issue.source_span_ids==[source+':span:0']


def test_thirteen_months_is_formal_error_without_model(home):
 import asyncio
 c,app=home
 value=json.loads((ROOT/'shared/examples/v0.2/rental.json').read_text())['terms']
 value.update(starts_at='2027-12-20T07:00:00Z',handover_deadline_at='2027-12-20T08:00:00Z',ends_at_exclusive='2029-01-20T07:00:00Z')
 d=dict(home_review_required=True,template='rental',terms=value,deal_id='formal',session_id='formal',version=1,timezone='UTC',property_address='Москва, улица Тестовая, дом 1',description='Аренда на 13 месяцев',home_request_sources=[dict(id='source',author='initiator',content='Аренда на 13 месяцев')],messages=[])
 async def forbidden(*args):raise AssertionError('Model must not run')
 app.state.home_reviewer=forbidden
 state=asyncio.run(hr.evaluate(d,'2026-12-01T00:00:00Z',app))
 assert state.get('stage')=='formal',state
 assert 'от 1 до 12' in state['message']
 hr.apply(d,state)
 assert not d['ready_for_generation'] and 'interview_recovery' not in d
 assert d['active_question']['field']=='ends_at_exclusive'


def test_past_sale_date_keeps_draft_and_targets_date_without_model(home):
 import asyncio
 c,app=home
 async def forbidden(*args):raise AssertionError('Do not bypass formal gate')
 app.state.home_reviewer=forbidden
 d=dict(home_review_required=True,template='sale',terms=dict(subject='Товар',amount_minor=100000,confirmation_deadline_at='2025-03-10T15:00:00Z'),deal_id='past-date',session_id='past-date',version=1,timezone='UTC',description='Дата требует уточнения',home_request_sources=[dict(id='source',author='initiator',content='Дата требует уточнения')],messages=[])
 before=dict(d['terms'])
 state=asyncio.run(hr.evaluate(d,'2027-01-01T00:00:00Z',app));hr.apply(d,state)
 assert state['stage']=='formal' and state['field']=='confirmation_deadline_at'
 assert d['terms']==before and not d['ready_for_generation']
 assert d['active_question']['field']=='confirmation_deadline_at'
 assert 'interview_recovery' not in d
 assert 'Какой будущий срок' in state['message']
