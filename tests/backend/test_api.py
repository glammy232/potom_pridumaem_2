import json
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from backend.app import create_app
from backend.storage import Wallet, Ledger
from conftest import ROOT

ORIGIN={'Origin':'http://127.0.0.1:5173'}

@pytest.fixture
def api(database_url):
    app=create_app(database_url)
    with TestClient(app, headers=ORIGIN) as client:
        yield client


def post(client,path,body=None,key=None):
    return client.post('/api/v1'+path,json=body if body is not None else {},headers={'Idempotency-Key':key or str(uuid4())})

def register(client, login):
    response=post(client,'/auth/register',dict(login=login,password='test-password-123',full_name='Иванов Иван'))
    assert response.status_code==201,response.text
    return response.json()['data']

def login(client, name):
    response=post(client,'/auth/login',dict(login=name,password='test-password-123'))
    assert response.status_code==200,response.text

def prepared(client,template='sale',**term_changes):
    register(client,'buyer'); register(client,'seller')
    response=post(client,'/deals',dict(template=template,description='Условия учебной сделки'))
    assert response.status_code==201,response.text
    deal=response.json()['data']; identifier=deal['deal_id']
    terms=json.loads((ROOT/f'shared/examples/v0.2/{template}.json').read_text())['terms']
    terms.update(term_changes)
    response=post(client,f'/deals/{identifier}/messages',dict(message_id='m1',text=json.dumps({'terms':terms}),expected_version=1))
    assert response.status_code==200,response.text
    assert response.json()['data']['ready_for_generation']
    response=post(client,f'/deals/{identifier}/prepare',dict(recipient_login='BUYER',expected_version=1,initial_time='2026-12-01T00:00:00Z',confirmed_amounts={k:v for k,v in terms.items() if k.endswith('_minor')},accept_escrow=True,property_address='Москва, улица Тестовая, дом 1, квартира 2'))
    assert response.status_code==200,response.text
    result=response.json()['data']; assert result['status']=='verified',result
    signature=dict(expected_version=1,dsl_sha256=result['verification']['dsl_sha256'])
    return identifier,signature

def legacy_second_signature(client,deal,signature):
    # Seed a pre-existing, signed-but-not-started contract to keep testing
    # recovery/manual launch of legacy records. Public signing starts now.
    from shared.models import SignatureRequest
    user_id=client.get('/api/v1/me').json()['data']['user_id']
    with client.app.state.store.transaction() as db:
        service=client.app.state.service
        return service.sign(db,service.deal(db,deal,user_id),user_id,SignatureRequest.model_validate(signature))


def signed(client,template='sale',**term_changes):
    deal,signature=prepared(client,template,**term_changes)
    response=post(client,f'/deals/{deal}/send',signature)
    assert response.status_code==200,response.text
    assert response.json()['data']['status']=='awaiting_approval'
    login(client,'buyer')
    assert legacy_second_signature(client,deal,signature)['status']=='ready'
    return deal,signature

def event(client,run,kind,at='2026-12-01T00:00:00Z',identifier=None,**payload):
    return post(client,f'/simulations/{run["simulation_id"]}/events',dict(event_id=identifier or str(uuid4()),expected_revision=run['revision'],type=kind,virtual_time=at,payload=payload))


def test_active_question_survives_recovery_then_resolves_day_clock_and_menu(database_url):
    from ai_adapter import GigaChatAi
    class Transport:
        calls=0
        async def complete(self,**call):
            self.calls+=1
            if self.calls>1:return 'broken JSON'
            return json.dumps(dict(template='rental',terms=dict(subject='Квартира',monthly_amount_minor=2500000,deposit_minor=0,
                starts_at='2027-01-01T00:00:00Z',ends_at_exclusive='2027-07-01T00:00:00Z'),
                property_address='г. Екатеринбург, ул. Ленина, д. 1, кв. 2',question_field='payment_day',assistant_message='Введите день оплаты'))
    transport=Transport()
    with TestClient(create_app(database_url,ai=GigaChatAi(transport)),headers=ORIGIN) as client:
        register(client,'dialogue_tenant')
        d=post(client,'/deals',dict(template='rental',description='Хочу снять квартиру',creator_role='payer',timezone='Asia/Yekaterinburg')).json()['data']
        identifier=d['deal_id']
        def send(text):
            response=post(client,f'/deals/{identifier}/messages',dict(message_id=str(uuid4()),text=text,expected_version=1))
            assert response.status_code==200,response.text
            return response.json()['data']
        send('Начальные условия')
        failed=send('Уточните, пожалуйста, вопрос')
        assert failed['interview_recovery']=='unparsed' and transport.calls==3
        assert client.get('/api/v1/deals/'+identifier).json()['data']['active_question']['field']=='payment_day'
        day=send('15')
        assert day['terms']['payment_day']==15 and day['terms']['monthly_amount_minor']==2500000
        assert 'вы должны подтвердить получение ключей' in day['assistant_message']
        anchored=send('Сразу в день начала аренды')
        assert '01.01.2027 вы должны' in anchored['assistant_message']
        saved=client.get('/api/v1/deals/'+identifier).json()['data']
        assert saved['active_question']['local_date']=='2027-01-01'
        clock=send('18:00')
        assert clock['terms']['handover_deadline_at']=='2027-01-01T13:00:00Z'
        assert '3 — свои условия' in clock['assistant_message']
        complete=send('2')
        assert complete['terms']['late_policy_preset']=='standard' and complete['ready_for_generation']
        assert complete['terms']['monthly_amount_minor']==2500000 and transport.calls==3


@pytest.mark.parametrize('endpoint',['accept','approvals'])
@pytest.mark.parametrize('template',['sale','service','rental'])
@pytest.mark.parametrize('creator_role',['payer','payee'])
def test_second_signature_atomically_starts_every_template_from_either_side(api,template,creator_role,endpoint):
    register(api,'initiator');register(api,'counterparty')
    login(api,'initiator')
    d=post(api,'/deals',dict(template=template,description='Сделка',creator_role=creator_role)).json()['data']
    identifier=d['deal_id']
    terms=json.loads((ROOT/f'shared/examples/v0.2/{template}.json').read_text())['terms']
    post(api,f'/deals/{identifier}/messages',dict(message_id='terms',expected_version=1,text=json.dumps({'terms':terms})))
    generated=post(api,f'/deals/{identifier}/prepare',dict(recipient_login='counterparty',expected_version=1,initial_time='2026-12-01T00:00:00Z',confirmed_amounts={k:v for k,v in terms.items() if k.endswith('_minor')},accept_escrow=True,property_address='Москва, улица Тестовая, дом 1, квартира 2')).json()['data']
    assert generated['status']=='verified'
    sig=dict(expected_version=1,dsl_sha256=generated['verification']['dsl_sha256'])
    sent=post(api,f'/deals/{identifier}/send',sig).json()['data']
    assert len(sent['approvals'])==1 and not sent.get('simulation_id')
    login(api,'counterparty')
    failed=post(api,f'/deals/{identifier}/{endpoint}',sig)
    assert failed.json()['error']['code']=='INSUFFICIENT_FUNDS'
    unchanged=api.get('/api/v1/deals/'+identifier).json()['data']
    assert len(unchanged['approvals'])==1 and not unchanged.get('simulation_id')
    payer='initiator' if creator_role=='payer' else 'counterparty'
    login(api,payer);post(api,'/wallet/topups',dict(amount_minor=10_000_000))
    login(api,'counterparty')
    accepted=post(api,f'/deals/{identifier}/{endpoint}',sig,key='accept-and-start')
    assert accepted.status_code==200,accepted.text
    result=accepted.json()['data']
    assert len(result['approvals'])==2 and result['status']=='active' and result['simulation_id']
    replay=post(api,f'/deals/{identifier}/{endpoint}',sig,key='accept-and-start').json()['data']
    assert replay==result
    run=api.get('/api/v1/simulations/'+result['simulation_id']).json()['data']
    expected=terms.get('monthly_amount_minor',terms.get('amount_minor'))+terms.get('deposit_minor',0)
    assert sum(r['amount_minor'] for r in run['state']['reserves'])==expected
    assert sum(op['amount_minor'] for op in run['operations'] if op['type']=='freeze')==expected
    assert post(api,f'/deals/{identifier}/{endpoint}',sig).json()['error']['code']=='ALREADY_STARTED'


@pytest.mark.parametrize('template',['sale','service','rental'])
def test_legacy_signed_contract_finishes_through_recipient_accept_without_duplicate_reserve(api,template):
    deal,sig=prepared(api,template)
    post(api,f'/deals/{deal}/send',sig)
    login(api,'buyer')
    assert legacy_second_signature(api,deal,sig)['status']=='ready'
    post(api,'/wallet/topups',dict(amount_minor=10_000_000))
    result=post(api,f'/deals/{deal}/accept',sig,key='legacy-accept')
    assert result.status_code==200,result.text
    started=result.json()['data']
    assert started['status']=='active' and len(started['approvals'])==2
    replay=post(api,f'/deals/{deal}/accept',sig,key='legacy-accept')
    assert replay.json()['data']==started
    run=api.get('/api/v1/simulations/'+started['simulation_id']).json()['data']
    terms=started['contract']['dsl']['terms']
    expected=terms.get('monthly_amount_minor',terms.get('amount_minor'))+terms.get('deposit_minor',0)
    assert sum(op['amount_minor'] for op in run['operations'] if op['type']=='freeze')==expected


def test_same_day_handover_pays_immediately_and_only_payer_can_start(api):
    deal,sig=signed(api,'rental',handover_deadline_at='2026-12-01T18:00:00Z')
    finance=api.get('/api/v1/me/finance').json()['data']
    assert finance['events'][0]['amount_minor']==5_000_000
    login(api,'seller')
    finance=api.get('/api/v1/me/finance').json()['data']
    assert finance['events'][0]['amount_minor']==2_500_000
    assert post(api,f'/deals/{deal}/simulations',sig).json()['error']['code']=='PAYER_START_REQUIRED'
    login(api,'buyer')
    post(api,'/wallet/topups',dict(amount_minor=5_000_000))
    run=post(api,f'/deals/{deal}/simulations',sig).json()['data']
    assert any(e['type']=='apartment_handover_confirmed' and e['actor_role']=='payer' for e in run['allowed_events'])
    confirmed=event(api,run,'apartment_handover_confirmed').json()['data']
    assert confirmed['state']['fulfilled']
    assert any(op['type']=='release' and op['amount_minor']==2_500_000 for op in confirmed['operations'])
    assert sum(r['amount_minor'] for r in confirmed['state']['reserves'])==2_500_000

def test_full_sale_shared_wallet_ledger_and_idempotency(api):
    deal,signature=signed(api)
    response=post(api,f'/deals/{deal}/simulations',signature)
    assert response.status_code==409 and response.json()['error']['code']=='INSUFFICIENT_FUNDS'
    assert api.get('/api/v1/me/finance').json()['data']['reserved_minor']==0
    top=post(api,'/wallet/topups',dict(amount_minor=5_000_000),key='topup-1')
    assert top.status_code==200,top.text
    assert post(api,'/wallet/topups',dict(amount_minor=5_000_000),key='topup-1').json()['data']==top.json()['data']
    started=post(api,f'/deals/{deal}/simulations',signature,key='start-1')
    assert started.status_code==201,started.text
    run=started.json()['data']
    assert post(api,f'/deals/{deal}/simulations',signature,key='start-1').json()['data']==run
    finance=api.get('/api/v1/me/finance').json()['data']
    assert finance['available_minor']==500_000 and finance['reserved_minor']==4_500_000
    response=event(api,run,'delivery_confirmed',identifier='deliver-1')
    assert response.status_code==200,response.text
    finished=response.json()['data']; assert finished['state']['lifecycle']=='completed'
    replay=event(api,run,'delivery_confirmed',identifier='deliver-1')
    assert replay.status_code==200 and replay.json()['data']==finished
    assert api.get('/api/v1/me/finance').json()['data']['reserved_minor']==0
    login(api,'seller')
    finance=api.get('/api/v1/me/finance').json()['data']
    assert finance['available_minor']==4_500_000 and finance['reserved_minor']==0
    rows=api.get('/api/v1/me/ledger').json()['data']['items']
    assert len([r for r in rows if r['type']=='release'])==1

def test_incoming_read_is_not_a_signature(api):
    deal,signature=prepared(api)
    post(api,f'/deals/{deal}/send',signature)
    login(api,'buyer')
    response=api.get('/api/v1/deals?direction=incoming').json()['data']
    assert response['unread_count']==1 and len(response['items'])==1
    post(api,f'/deals/{deal}/read')
    assert api.get('/api/v1/deals?direction=incoming').json()['data']['unread_count']==0
    assert len(api.get(f'/api/v1/deals/{deal}').json()['data']['approvals'])==1
    assert post(api,f'/deals/{deal}/simulations',signature).json()['error']['code']=='APPROVALS_REQUIRED'

def test_revise_invalidates_hash_and_recipient_access(api):
    deal,signature=signed(api)
    login(api,'seller')
    response=post(api,f'/deals/{deal}/revise',dict(expected_version=1,description='Новые условия'))
    assert response.status_code==200,response.text
    d=response.json()['data']
    assert d['version']==2 and not d['approvals'] and d['verification'] is None
    assert post(api,f'/deals/{deal}/send',signature).json()['error']['code']=='VERSION_CONFLICT'
    login(api,'buyer')
    assert api.get(f'/api/v1/deals/{deal}').status_code==404

def test_normalized_registration_sessions_csrf_and_wrong_password(api):
    user=register(api,'  BUYER  ')
    assert user['login']=='buyer'
    assert post(api,'/auth/register',dict(login='Buyer',password='different-password')).status_code==409
    response=post(api,'/auth/login',dict(login='buyer',password='incorrect-password'))
    assert response.status_code==401
    # Existing session remains intact after a failed login.
    assert api.get('/api/v1/me').json()['data']['login']=='buyer'
    assert api.post('/api/v1/auth/logout',json={},headers={'Origin':'https://evil.example'}).status_code==403
    post(api,'/auth/logout')
    assert api.get('/api/v1/me').status_code==401
    login(api,'buyer')
    assert api.get('/api/v1/me').status_code==200

def test_wrong_hash_foreign_access_and_message_retries(api):
    deal,signature=prepared(api)
    bad=dict(signature,dsl_sha256='0'*64)
    assert post(api,f'/deals/{deal}/send',bad).json()['error']['code']=='HASH_CONFLICT'
    register(api,'stranger')
    assert api.get(f'/api/v1/deals/{deal}').status_code==404
    assert post(api,f'/deals/{deal}/approvals',signature).status_code==404

def test_shared_wallet_prevents_double_reservation_across_contracts(api):
    first,signature=signed(api)
    post(api,'/wallet/topups',dict(amount_minor=5_000_000))
    # Prepare two independent contracts competing for the same shared balance.
    login(api,'seller')
    deal=post(api,'/deals',dict(template='sale',description='Второй ноутбук')).json()['data']['deal_id']
    terms=json.loads((ROOT/'shared/examples/v0.2/sale.json').read_text())['terms']
    post(api,f'/deals/{deal}/messages',dict(message_id='m1',text=json.dumps({'terms':terms}),expected_version=1))
    prep=post(api,f'/deals/{deal}/prepare',dict(recipient_login='buyer',expected_version=1,initial_time='2026-12-01T00:00:00Z',confirmed_amounts={k:v for k,v in terms.items() if k.endswith('_minor')},accept_escrow=True,property_address='Москва, улица Тестовая, дом 1, квартира 2')).json()['data']
    sig=dict(expected_version=1,dsl_sha256=prep['verification']['dsl_sha256'])
    post(api,f'/deals/{deal}/send',sig); login(api,'buyer'); legacy_second_signature(api,deal,sig)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(post,api,f'/deals/{identifier}/simulations',body) for identifier,body in ((first,signature),(deal,sig))]
        results=[f.result() for f in futures]
    assert sorted(r.status_code for r in results)==[201,409]
    rejected=next(r for r in results if r.status_code==409)
    assert rejected.json()['error']['code']=='INSUFFICIENT_FUNDS'
    finance=api.get('/api/v1/me/finance').json()['data']
    assert finance['available_minor']==500_000 and finance['reserved_minor']==4_500_000

def test_rental_global_clock_late_settlement_on_wallet_topup(api):
    deal,signature=signed(api,'rental')
    post(api,'/wallet/topups',dict(amount_minor=10_000_000))
    response=post(api,f'/deals/{deal}/simulations',signature)
    assert response.status_code==201,response.text
    run=response.json()['data']
    run=event(api,run,'apartment_handover_confirmed').json()['data']
    advanced=event(api,run,'advance_time',at='2027-03-06T00:00:00Z')
    assert advanced.status_code==200,advanced.text
    run=advanced.json()['data']
    assert run['state']['payments'][3]['accrued_penalty_minor']==5000
    finance=post(api,'/wallet/topups',dict(amount_minor=2_505_000)).json()['data']
    assert finance['available_minor']==0 and finance['reserved_minor']==2_500_000
    refreshed=api.get(f'/api/v1/simulations/{run["simulation_id"]}').json()['data']
    assert refreshed['state']['payments'][3]['status']=='paid'
    login(api,'seller')
    assert api.get('/api/v1/me/finance').json()['data']['available_minor']==10_005_000

def test_database_survives_app_restart(database_url):
    url=database_url
    with TestClient(create_app(url),headers=ORIGIN) as client:
        register(client,'buyer')
        post(client,'/wallet/topups',dict(amount_minor=12345))
    with TestClient(create_app(url),headers=ORIGIN) as client:
        login(client,'buyer')
        assert client.get('/api/v1/me/finance').json()['data']['available_minor']==12345

def test_concurrent_topup_retry_creates_one_ledger_entry(api):
    from concurrent.futures import ThreadPoolExecutor
    register(api,'buyer')
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses=list(pool.map(lambda _:post(api,'/wallet/topups',dict(amount_minor=10000),key='same-command'),range(2)))
    assert all(r.status_code==200 for r in responses)
    assert api.get('/api/v1/me/finance').json()['data']['available_minor']==10000
    assert len(api.get('/api/v1/me/ledger').json()['data']['items'])==1

def test_conflicting_event_revision_and_atomic_rollback(api):
    deal,signature=signed(api)
    post(api,'/wallet/topups',dict(amount_minor=5_000_000))
    run=post(api,f'/deals/{deal}/simulations',signature).json()['data']
    # Invalid actor must not modify money or leave a ledger entry.
    login(api,'seller')
    response=event(api,run,'delivery_confirmed')
    assert response.status_code==409,response.text
    login(api,'buyer')
    finance=api.get('/api/v1/me/finance').json()['data']
    assert finance['available_minor']==500_000 and finance['reserved_minor']==4_500_000
    changed=event(api,run,'dispute_opened').json()['data']
    assert changed['revision']>run['revision']
    stale=event(api,run,'delivery_confirmed')
    assert stale.status_code==409 and stale.json()['error']['code']=='REVISION_CONFLICT'
    collision=post(api,'/wallet/topups',dict(amount_minor=100),key='collision')
    assert collision.status_code==200
    assert post(api,'/wallet/topups',dict(amount_minor=101),key='collision').json()['error']['code']=='IDEMPOTENCY_CONFLICT'

def test_conflicts_are_persisted_and_block_generation_until_user_correction(api):
    register(api,'buyer'); register(api,'seller')
    identifier=post(api,'/deals',dict(template='sale',description='Ноутбук')).json()['data']['deal_id']
    terms=json.loads((ROOT/'shared/examples/v0.2/sale.json').read_text())['terms']
    reply=post(api,f'/deals/{identifier}/messages',dict(message_id='conflict',text=json.dumps({'terms':terms,'conflicting_fields':[{'path':'/terms/amount_minor','message':'Какая цена: 45 000 или 40 000?'}]}),expected_version=1))
    assert reply.status_code==200,reply.text
    result=reply.json()['data']
    assert not result['ready_for_generation'] and result['missing_fields']==[] and result['conflicting_fields']
    saved=api.get(f'/api/v1/deals/{identifier}').json()['data']
    assert saved['conflicting_fields']==result['conflicting_fields']
    blocked=post(api,f'/deals/{identifier}/prepare',dict(recipient_login='buyer',expected_version=1,initial_time='2026-12-01T00:00:00Z',confirmed_amounts={k:v for k,v in terms.items() if k.endswith('_minor')},accept_escrow=True,property_address='Москва, улица Тестовая, дом 1, квартира 2'))
    assert blocked.status_code==409 and blocked.json()['error']['code']=='INCOMPLETE'
    corrected=post(api,f'/deals/{identifier}/messages',dict(message_id='correction',text=json.dumps({'terms':{'amount_minor':4_000_000}}),expected_version=1))
    assert corrected.status_code==200,corrected.text
    assert corrected.json()['data']['ready_for_generation'] and corrected.json()['data']['conflicting_fields']==[]
    assert corrected.json()['data']['terms']['amount_minor']==4_000_000


def test_repeated_signature_has_one_relational_row(api):
    from backend.storage import RELATIONAL
    from sqlalchemy import func
    deal,signature=prepared(api)
    first=post(api,f'/deals/{deal}/send',signature)
    second=post(api,f'/deals/{deal}/send',signature)
    assert first.status_code==second.status_code==200
    with api.app.state.store.transaction() as db:
        t=RELATIONAL['signatures']
        assert db.scalar(select(func.count()).select_from(t).where(t.c.deal_id==deal))==1


def test_failure_after_money_write_rolls_back_every_table(api, monkeypatch):
    from backend.storage import Store, RELATIONAL
    from sqlalchemy import func
    deal,signature=signed(api)
    post(api,'/wallet/topups',dict(amount_minor=5_000_000))
    original=Store.put
    def broken(db,key,kind,data):
        original(db,key,kind,data)
        if kind=='run':
            raise RuntimeError('injected failure after money and reserve writes')
    monkeypatch.setattr(Store,'put',staticmethod(broken))
    with pytest.raises(RuntimeError,match='injected failure'):
        post(api,f'/deals/{deal}/simulations',signature,key='rollback')
    assert api.get('/api/v1/me/finance').json()['data']['available_minor']==5_000_000
    assert len(api.get('/api/v1/me/ledger').json()['data']['items'])==1
    with api.app.state.store.transaction() as db:
        for name in ('executions','reserves'):
            assert db.scalar(select(func.count()).select_from(RELATIONAL[name]))==0
    monkeypatch.setattr(Store,'put',staticmethod(original))
    assert post(api,f'/deals/{deal}/simulations',signature,key='rollback').status_code==201


def test_concurrent_starts_cannot_spend_same_wallet(api):
    from concurrent.futures import ThreadPoolExecutor
    deal,signature=signed(api)
    post(api,'/wallet/topups',dict(amount_minor=5_000_000))
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda i:post(api,f'/deals/{deal}/simulations',signature,key=f'start-{i}'),range(2)))
    assert sorted(r.status_code for r in results)==[201,409]
    balance=api.get('/api/v1/me/finance').json()['data']
    assert balance['available_minor']==500_000 and balance['reserved_minor']==4_500_000


def test_backfill_active_execution_and_replay_after_restart(database_url, monkeypatch):
    from alembic import command
    from alembic.config import Config
    from backend.storage import RELATIONAL
    from sqlalchemy import func
    monkeypatch.setenv('DATABASE_URL',database_url)
    with TestClient(create_app(database_url),headers=ORIGIN) as client:
        deal,signature=signed(client)
        post(client,'/wallet/topups',dict(amount_minor=5_000_000),key='migrated-topup')
        run=post(client,f'/deals/{deal}/simulations',signature,key='migrated-start').json()['data']
        run=event(client,run,'dispute_opened',identifier='migrated-event').json()['data']
        before=client.get('/api/v1/me/finance').json()['data']
    config=Config(str(ROOT/'alembic.ini'))
    command.downgrade(config,'0001')
    command.upgrade(config,'head')
    with TestClient(create_app(database_url),headers=ORIGIN) as client:
        login(client,'buyer')
        assert client.get('/api/v1/me/finance').json()['data']==before
        assert post(client,f'/deals/{deal}/simulations',signature,key='migrated-start').status_code==201
        replay=post(client,'/wallet/topups',dict(amount_minor=5_000_000),key='migrated-topup')
        assert replay.status_code==200
        assert client.get('/api/v1/me/finance').json()['data']==before
        with client.app.state.store.transaction() as db:
            for name in ('reserves','execution_events','signatures'):
                assert db.scalar(select(func.count()).select_from(RELATIONAL[name]))>0


def test_database_constraints_reject_invalid_direct_writes(api):
    from backend.storage import RELATIONAL, User
    from sqlalchemy.exc import DBAPIError
    deal,signature=signed(api)
    store=api.app.state.store
    with store.transaction() as db:
        t=RELATIONAL['signatures']
        approval=dict(db.execute(select(t).where(t.c.deal_id==deal)).mappings().first())
    invalid_writes=[
        lambda db:db.execute(t.insert().values(**approval)),
        lambda db:db.execute(t.update().where(t.c.deal_id==deal).values(dsl_sha256='0'*64)),
        lambda db:db.execute(RELATIONAL['contract_versions'].update().where(RELATIONAL['contract_versions'].c.deal_id==deal).values(data={'changed':True})),
        lambda db:db.execute(RELATIONAL['contract_versions'].delete().where(RELATIONAL['contract_versions'].c.deal_id==deal)),
        lambda db:db.execute(Wallet.__table__.update().values(available_minor=-1)),
        lambda db:db.execute(User.__table__.insert().values(id='invalid',login=' BUYER ',password_hash='x')),
        lambda db:db.execute(RELATIONAL['reserves'].insert().values(execution_id='missing',reserve_id='payment',user_id=approval['party_id'],kind='payment',amount_minor=1)),
    ]
    for invalid in invalid_writes:
        with pytest.raises(DBAPIError):
            with store.transaction() as db:
                invalid(db)


def test_startup_requires_explicit_migration(tmp_path):
    from backend.storage import Store
    store=Store('sqlite:///'+str(tmp_path/'unmigrated.sqlite3'))
    try:
        with pytest.raises(RuntimeError,match='alembic upgrade head'):
            store.initialize()
        from sqlalchemy import inspect
        assert inspect(store.engine).get_table_names()==[]
    finally:
        store.engine.dispose()


def test_wallet_bigint_overflow_is_rejected_without_ledger_write(api):
    user=register(api,'buyer')
    with api.app.state.store.transaction() as db:
        db.get(Wallet,user['user_id']).available_minor=9223372036854775807
    response=post(api,'/wallet/topups',dict(amount_minor=1))
    assert response.status_code==422 and response.json()['error']['code']=='INVALID_AMOUNT'
    assert api.get('/api/v1/me/finance').json()['data']['available_minor']==9223372036854775807
    assert api.get('/api/v1/me/ledger').json()['data']['items']==[]


def test_archived_unsigned_version_identity_cannot_be_changed(api):
    from backend.storage import RELATIONAL
    from sqlalchemy.exc import DBAPIError
    register(api,'creator')
    deal=post(api,'/deals',dict(template='sale',description='Черновик')).json()['data']['deal_id']
    assert post(api,f'/deals/{deal}/revise',dict(expected_version=1,description='Новая версия')).status_code==200
    t=RELATIONAL['contract_versions']
    with pytest.raises(DBAPIError):
        with api.app.state.store.transaction() as db:
            db.execute(t.update().where(t.c.deal_id==deal,t.c.version==1).values(version=99))


def test_account_changes_preserve_signed_identity_and_revoke_other_sessions(api):
    client = api
    app = client.app
    deal_id, signature = signed(client)
    before = client.get(f'/api/v1/deals/{deal_id}').json()['data']
    assert post(client, '/me/login', dict(login='buyer_new', password='wrong-password')).status_code == 401
    changed = post(client, '/me/login', dict(login='buyer_new', password='test-password-123'))
    assert changed.status_code == 200, changed.text
    after = client.get(f'/api/v1/deals/{deal_id}').json()['data']
    assert after['recipient_login'] == 'buyer_new'
    assert after['contract'] == before['contract']
    assert after['verification']['dsl_sha256'] == signature['dsl_sha256']
    assert after['approvals'] == before['approvals']
    with TestClient(app, headers=ORIGIN) as other:
        login(other, 'buyer_new')
        assert post(client, '/me/password', dict(current_password='wrong', new_password='new-test-password')).status_code == 401
        changed = post(client, '/me/password', dict(current_password='test-password-123', new_password='new-test-password'))
        assert changed.status_code == 200, changed.text
        assert client.get('/api/v1/me').status_code == 200
        assert other.get('/api/v1/me').status_code == 401
        old = post(other, '/auth/login', dict(login='buyer_new', password='test-password-123'))
        assert old.status_code == 401
        assert post(other, '/auth/login', dict(login='buyer_new', password='new-test-password')).status_code == 200


def test_recipient_lookup_normalizes_login_and_requires_other_authenticated_user(api):
    response=api.get('/api/v1/users/lookup?login=buyer')
    assert response.status_code==401
    register(api,'buyer'); register(api,'seller')
    response=api.get('/api/v1/users/lookup?login=%20%40BUYER%20')
    assert response.status_code==200
    assert response.json()['data']=={'login':'buyer'}
    assert api.get('/api/v1/users/lookup?login=seller').json()['error']['code']=='SELF_INVITATION'
    assert api.get('/api/v1/users/lookup?login=nobody').json()['error']['code']=='NOT_FOUND'


def test_delete_unsigned_draft_is_owner_only_versioned_and_idempotent(api):
    register(api,'owner')
    d=post(api,'/deals',dict(template='sale',description='Неподписанный черновик')).json()['data']
    identifier=d['deal_id'];path=f'/deals/{identifier}/delete'
    register(api,'other')
    assert post(api,path,dict(expected_version=1)).status_code==404
    login(api,'owner')
    assert post(api,path,dict(expected_version=2)).json()['error']['code']=='VERSION_CONFLICT'
    body=dict(expected_version=1)
    response=post(api,path,body,key='delete-draft')
    assert response.status_code==200 and response.json()['data']['deleted']
    assert post(api,path,body,key='delete-draft').json()['data']==response.json()['data']
    assert api.get('/api/v1/deals/'+identifier).status_code==404
    assert not api.get('/api/v1/deals').json()['data']['items']
    assert post(api,f'/deals/{identifier}/messages',dict(message_id='after-delete',expected_version=1,text='пример')).status_code==404


def test_sent_contract_with_one_signature_can_be_recalled_and_deleted(api):
    identifier,signature=prepared(api)
    post(api,f'/deals/{identifier}/send',signature)
    assert api.get('/api/v1/deals/'+identifier).json()['data']['can_delete']
    assert post(api,f'/deals/{identifier}/delete',dict(expected_version=1)).json()['data']['deleted']
    login(api,'buyer')
    assert api.get('/api/v1/deals/'+identifier).status_code==404
    assert not api.get('/api/v1/deals').json()['data']['items']
    assert post(api,f'/deals/{identifier}/approvals',signature).status_code==404


def test_two_signatures_prevent_delete_even_before_execution_and_after_revision(api):
    identifier,signature=signed(api)
    login(api,'seller')
    assert not api.get('/api/v1/deals/'+identifier).json()['data']['can_delete']
    assert post(api,f'/deals/{identifier}/delete',dict(expected_version=1)).json()['error']['code']=='SIGNED_CONTRACT'
    revised=post(api,f'/deals/{identifier}/revise',dict(expected_version=1,description='Новая версия')).json()['data']
    assert not revised['approvals']
    assert not api.get('/api/v1/deals/'+identifier).json()['data']['can_delete']


def test_running_contract_cannot_be_deleted_or_cancelled_but_dispute_is_available(api):
    identifier,signature=signed(api)
    post(api,'/wallet/topups',dict(amount_minor=5_000_000))
    run=post(api,f'/deals/{identifier}/simulations',signature).json()['data']
    login(api,'seller')
    assert post(api,f'/deals/{identifier}/delete',dict(expected_version=1)).json()['error']['code']=='SIGNED_CONTRACT'
    assert not any(e['type'].startswith('cancel_') for e in run['allowed_events'])
    assert event(api,run,'cancel_requested').json()['error']['code']=='DISPUTE_REQUIRED'
    response=event(api,run,'dispute_opened')
    assert response.status_code==200 and response.json()['data']['state']['lifecycle']=='disputed'


def test_rental_clock_conflict_is_explained_in_interview_before_generation(api):
    register(api,'buyer');register(api,'seller')
    d=post(api,'/deals',dict(template='rental',description='Аренда на шесть месяцев')).json()['data']
    identifier=d['deal_id']
    terms=json.loads((ROOT/'shared/examples/v0.2/rental.json').read_text())['terms']
    terms.update(starts_at='2026-09-01T00:00:00Z',ends_at_exclusive='2027-03-01T00:00:00Z',handover_deadline_at='2026-09-04T00:00:00Z')
    answer=post(api,f'/deals/{identifier}/messages',dict(message_id='rental-terms',expected_version=1,text=json.dumps({'terms':terms}))).json()['data']
    assert not answer['ready_for_generation']
    assert answer['conflicting_fields'][0]['path']=='/terms/starts_at'
    assert '01.12.2026' in answer['assistant_message'] and answer['assistant_message'].count('?')==1
    assert answer['terms']==terms
    response=post(api,f'/deals/{identifier}/prepare',dict(expected_version=1,recipient_login='buyer',initial_time='2026-12-01T00:00:00Z',confirmed_amounts={k:v for k,v in terms.items() if k.endswith('_minor')},accept_escrow=True,property_address='Москва, улица Тестовая, дом 1, квартира 2'))
    assert response.json()['error']['code']=='START_TIME_CONFLICT'
    terms.update(starts_at='2026-12-01T00:00:00Z',ends_at_exclusive='2027-06-01T00:00:00Z',handover_deadline_at='2026-12-04T00:00:00Z')
    answer=post(api,f'/deals/{identifier}/messages',dict(message_id='fixed-dates',expected_version=1,text=json.dumps({'terms':terms}))).json()['data']
    assert answer['ready_for_generation'] and not answer['conflicting_fields']
    result=post(api,f'/deals/{identifier}/prepare',dict(expected_version=1,recipient_login='buyer',initial_time='2026-12-01T00:00:00Z',confirmed_amounts={k:v for k,v in terms.items() if k.endswith('_minor')},accept_escrow=True,property_address='Москва, улица Тестовая, дом 1, квартира 2')).json()['data']
    assert result['status']=='verified',result
    signature=dict(expected_version=1,dsl_sha256=result['verification']['dsl_sha256'])
    assert post(api,f'/deals/{identifier}/send',signature).json()['data']['status']=='awaiting_approval'


def test_invalid_rental_calendar_fails_before_ai_and_does_not_leave_busy_lease(api):
    register(api,'buyer');register(api,'seller')
    d=post(api,'/deals',dict(template='rental',description='Аренда')).json()['data'];identifier=d['deal_id']
    terms=json.loads((ROOT/'shared/examples/v0.2/rental.json').read_text())['terms']
    terms['ends_at_exclusive']='2029-01-01T00:00:00Z'
    post(api,f'/deals/{identifier}/messages',dict(message_id='rental-terms',expected_version=1,text=json.dumps({'terms':terms})))
    response=post(api,f'/deals/{identifier}/prepare',dict(expected_version=1,recipient_login='buyer',initial_time='2026-12-01T00:00:00Z',confirmed_amounts={k:v for k,v in terms.items() if k.endswith('_minor')},accept_escrow=True,property_address='Москва, улица Тестовая, дом 1, квартира 2'))
    assert response.status_code==409,response.text
    assert response.json()['error']['code']=='INVALID_SCHEDULE'
    assert '1 до 12' in response.json()['error']['message']
    current=api.get('/api/v1/deals/'+identifier).json()['data']
    assert not current.get('busy_token') and current['status']!='generating'


def test_clock_change_after_verification_blocks_signature_before_sending(api):
    from backend.storage import Record
    identifier,signature=prepared(api)
    with api.app.state.store.transaction() as db:
        api.app.state.store.put(db,'clock','context',dict(virtual_time='2026-12-02T00:00:00Z'))
    response=post(api,f'/deals/{identifier}/send',signature)
    assert response.json()['error']['code']=='START_TIME_CONFLICT'
    d=api.get('/api/v1/deals/'+identifier).json()['data']
    assert not d['approvals'] and not d.get('sent_at')


@pytest.mark.parametrize('template',['sale','service','rental'])
@pytest.mark.parametrize('creator_role',['payer','payee'])
def test_each_scenario_supports_creator_on_either_payment_side(api,template,creator_role):
    owner=register(api,'initiator');other=register(api,'counterparty')
    login(api,'initiator')
    d=post(api,'/deals',dict(template=template,description='Сделка',creator_role=creator_role)).json()['data']
    terms=json.loads((ROOT/f'shared/examples/v0.2/{template}.json').read_text())['terms']
    post(api,f"/deals/{d['deal_id']}/messages",dict(message_id='terms',expected_version=1,text=json.dumps({'terms':terms})))
    g=post(api,f"/deals/{d['deal_id']}/prepare",dict(recipient_login='counterparty',expected_version=1,initial_time='2026-12-01T00:00:00Z',confirmed_amounts={k:v for k,v in terms.items() if k.endswith('_minor')},accept_escrow=True,property_address='Москва, улица Тестовая, дом 1, квартира 2')).json()['data']
    assert g['status']=='verified',g
    parties={p['party_id']:p['role'] for p in g['contract']['parties']}
    assert parties[owner['user_id']]==creator_role
    assert parties[other['user_id']]==('payee' if creator_role=='payer' else 'payer')
    sig=dict(expected_version=1,dsl_sha256=g['verification']['dsl_sha256'])
    assert post(api,f"/deals/{d['deal_id']}/send",sig).json()['data']['status']=='awaiting_approval'
    login(api,'counterparty')
    assert legacy_second_signature(api,d['deal_id'],sig)['status']=='ready'
    payer='initiator' if creator_role=='payer' else 'counterparty'
    login(api,payer);post(api,'/wallet/topups',dict(amount_minor=10_000_000))
    run=post(api,f"/deals/{d['deal_id']}/simulations",sig)
    assert run.status_code==201,run.text
    assert run.json()['data']['state']['reserves']


def test_total_amount_requires_explicit_confirmation_and_accepts_user_correction(api):
    register(api,'buyer');register(api,'seller')
    identifier=post(api,'/deals',dict(template='service',description='Укладка плитки')).json()['data']['deal_id']
    terms=json.loads((ROOT/'shared/examples/v0.2/service.json').read_text())['terms']
    terms['amount_minor']=70_000_000
    post(api,f'/deals/{identifier}/messages',dict(message_id='terms',expected_version=1,text=json.dumps({'terms':terms})))
    base=dict(recipient_login='buyer',expected_version=1,initial_time='2026-12-01T00:00:00Z')
    assert post(api,f'/deals/{identifier}/prepare',base).json()['error']['code']=='MONEY_CONFIRMATION_REQUIRED'
    assert post(api,f'/deals/{identifier}/prepare',{**base,'confirmed_amounts':{'amount_minor':700000}}).json()['error']['code']=='ESCROW_POLICY_REQUIRED'
    g=post(api,f'/deals/{identifier}/prepare',{**base,'confirmed_amounts':{'amount_minor':700000},'accept_escrow':True}).json()['data']
    assert g['status']=='verified' and g['contract']['dsl']['terms']['amount_minor']==700000


def test_future_rental_can_be_verified_and_signed_without_replacing_start(api):
    register(api,'buyer');register(api,'seller')
    d=post(api,'/deals',dict(template='rental',description='Аренда с января')).json()['data']
    identifier=d['deal_id']
    terms=json.loads((ROOT/'shared/examples/v0.2/rental.json').read_text())['terms']
    terms.update(starts_at='2027-01-01T00:00:00Z',ends_at_exclusive='2027-07-01T00:00:00Z',handover_deadline_at='2027-01-04T00:00:00Z')
    answer=post(api,f'/deals/{identifier}/messages',dict(message_id='dates',expected_version=1,text=json.dumps({'terms':terms}))).json()['data']
    assert answer['ready_for_generation'] and answer['terms']==terms
    g=post(api,f'/deals/{identifier}/prepare',dict(expected_version=1,recipient_login='buyer',initial_time='2026-12-01T00:00:00Z',confirmed_amounts={k:v for k,v in terms.items() if k.endswith('_minor')},accept_escrow=True,property_address='Москва, улица Тестовая, дом 1, квартира 2')).json()['data']
    assert g['status']=='verified',g
    sig=dict(expected_version=1,dsl_sha256=g['verification']['dsl_sha256'])
    assert post(api,f'/deals/{identifier}/send',sig).json()['data']['status']=='awaiting_approval'
    login(api,'buyer')
    original_clock=api.get('/api/v1/context').json()['data']['virtual_time']
    assert post(api,'/wallet/topups',dict(amount_minor=100_000_000)).status_code==200
    started=post(api,f'/deals/{identifier}/accept',sig)
    assert started.status_code==200,started.text
    accepted=started.json()['data']
    assert accepted['status']=='active' and len(accepted['approvals'])==2
    run=api.get('/api/v1/simulations/'+accepted['simulation_id']).json()['data']
    assert api.get('/api/v1/context').json()['data']['virtual_time']==original_clock
    assert run['state']['virtual_time']==original_clock
    assert not any(e['type']=='apartment_handover_confirmed' for e in run['allowed_events'])
    denied=post(api,f"/simulations/{run['simulation_id']}/events",dict(event_id='early-handover',expected_revision=run['revision'],type='apartment_handover_confirmed',virtual_time=original_clock,payload={}))
    assert denied.status_code==409,denied.text
    advanced=post(api,f"/simulations/{run['simulation_id']}/events",dict(event_id='start-date',expected_revision=run['revision'],type='advance_time',virtual_time=terms['starts_at'],payload={}))
    assert advanced.status_code==200,advanced.text
    assert any(e['type']=='apartment_handover_confirmed' for e in advanced.json()['data']['allowed_events'])
    saved=api.get('/api/v1/deals/'+identifier).json()['data']
    assert saved['terms']==terms and len(saved['approvals'])==2


def test_custom_deal_title_is_trimmed_and_persists_in_detail_and_list(api):
    register(api,'title_owner')
    result=post(api,'/deals',dict(template='rental',description='Аренда квартиры',title='  Квартира на Ленина  ')).json()['data']
    assert result['title']=='Квартира на Ленина'
    assert api.get('/api/v1/deals/'+result['deal_id']).json()['data']['title']==result['title']
    assert api.get('/api/v1/deals').json()['data']['items'][0]['title']==result['title']

def test_http_preserves_semantic_duration_and_asks_one_missing_condition(database_url):
    from fastapi.testclient import TestClient
    from backend.app import create_app
    from uuid import uuid4
    from ai_adapter import GigaChatAi
    def turn(terms,**metadata):
        return dict(template='rental',terms=terms,question_field='starts_at',assistant_message='С какой даты начинается аренда?',**metadata)
    class Transport:
        def __init__(self,*responses):self.responses=list(responses);self.calls=[]
        async def complete(self,**call):
            self.calls.append(call)
            return json.dumps(self.responses.pop(0),ensure_ascii=False)
    first=turn(dict(subject='Бокс',monthly_amount_minor=900000),rental_duration_months=6)
    second=turn(dict(starts_at='2027-02-01T00:00:00Z'))
    second.update(question_field='payment_day',assistant_message='Какого числа вносить следующие платежи?')
    transport=Transport(first,second)
    with TestClient(create_app(database_url,ai=GigaChatAi(transport)),headers={'Origin':'http://127.0.0.1:5173'}) as client:
        def post(path,body):
            response=client.post('/api/v1'+path,json=body,headers={'Idempotency-Key':str(uuid4())})
            assert response.status_code<400,response.text
            return response.json()['data']
        post('/auth/register',dict(login='semantic_owner',password='test-password-123'))
        d=post('/deals',dict(template='rental',description='Бокс на полгода по 9000 в месяц'))
        identifier=d['deal_id']
        post('/deals/'+identifier+'/messages',dict(message_id='one',expected_version=1,text=d['description']))
        current=client.get('/api/v1/deals/'+identifier).json()['data']
        assert current['rental_duration_months']==6
        result=post('/deals/'+identifier+'/messages',dict(message_id='two',expected_version=1,text='Начинаем первого февраля 2027'))
        assert result['terms']['ends_at_exclusive']=='2027-08-01T00:00:00Z'
        assert result['terms']['monthly_amount_minor']==900000
        from shared.interview_questions import QUESTIONS
        assert result['assistant_message']==QUESTIONS['property_address']
        assert json.loads(transport.calls[1]['user'])['draft']['rental_duration_months']==6


def test_unnamed_recipient_can_receive_but_must_complete_profile_before_signing(api):
    deal,sig=prepared(api)
    login(api,'buyer')
    with api.app.state.store.transaction() as db:
        from backend.storage import Record,User
        user=db.scalar(select(User).where(User.login=='buyer'))
        db.delete(db.get(Record,'profile:'+user.id))
    login(api,'seller')
    sent=post(api,f'/deals/{deal}/send',sig)
    assert sent.status_code==200,sent.text
    login(api,'buyer')
    denied=post(api,f'/deals/{deal}/approvals',sig)
    assert denied.json()['error']['code']=='PROFILE_NAME_REQUIRED'
    assert post(api,'/me/profile',dict(full_name='Петров Пётр')).status_code==200
    post(api,'/wallet/topups',dict(amount_minor=10_000_000))
    approved=post(api,f'/deals/{deal}/approvals',sig)
    assert approved.status_code==200,approved.text
    name=next(a['full_name'] for a in approved.json()['data']['approvals'] if a['party_id']==user.id)
    assert name=='Петров Пётр'
    assert post(api,'/me/profile',dict(full_name='Сидоров Пётр')).status_code==200
    saved=api.get('/api/v1/deals/'+deal).json()['data']
    assert next(a['full_name'] for a in saved['approvals'] if a['party_id']==user.id)=='Петров Пётр'
    assert saved['verification']['dsl_sha256']==sig['dsl_sha256']


def test_profile_name_requires_surname_and_given_name(api):
    register(api,'name_owner')
    assert post(api,'/me/profile',dict(full_name='Иван')).status_code==422
    assert post(api,'/me/profile',dict(full_name='  Иванов   Иван  ')).json()['data']['full_name']=='Иванов Иван'


def test_rental_address_is_required_and_frozen_in_verified_snapshot(api):
    register(api,'address_buyer');register(api,'address_owner')
    deal=post(api,'/deals',dict(template='rental',description='Квартира')).json()['data']
    terms=json.loads((ROOT/'shared/examples/v0.2/rental.json').read_text())['terms']
    post(api,f"/deals/{deal['deal_id']}/messages",dict(message_id='terms',text=json.dumps({'terms':terms}),expected_version=1))
    body=dict(recipient_login='address_buyer',expected_version=1,initial_time=terms['starts_at'],confirmed_amounts={k:v for k,v in terms.items() if k.endswith('_minor')},accept_escrow=True)
    path=f"/deals/{deal['deal_id']}/prepare"
    assert post(api,path,body).json()['error']['code']=='ADDRESS_REQUIRED'
    address='Москва, улица Тестовая, дом 1, квартира 2'
    result=post(api,path,{**body,'property_address':address}).json()['data']
    assert result['status']=='verified' and result['contract']['property_address']==address
    from shared.models import ContractSnapshot,canonical_hash
    assert canonical_hash(ContractSnapshot.model_validate(result['contract']))==result['verification']['dsl_sha256']
    assert post(api,path,{**body,'property_address':'Другой город, другой дом'}).json()['error']['code']=='REVISE_REQUIRED'


def test_execution_history_and_operations_are_real_and_not_duplicated_for_two_wallets(api):
    deal,sig=signed(api,'rental')
    post(api,'/wallet/topups',dict(amount_minor=10_000_000))
    run=post(api,f'/deals/{deal}/simulations',sig).json()['data']
    assert len(run['operations'])==2
    assert {op['reserve_id'] for op in run['operations']}=={'deposit','payment-001'}
    assert run['history'][0]['type']=='started'
    result=post(api,f"/simulations/{run['simulation_id']}/events",dict(event_id='handover-history',expected_revision=run['revision'],type='apartment_handover_confirmed',virtual_time=run['state']['virtual_time'],payload={}))
    assert result.status_code==200,result.text
    value=result.json()['data']
    assert len([op for op in value['operations'] if op['type']=='release'])==1
    assert any(h['type']=='result_confirmed' for h in value['history'])
    persisted=api.get('/api/v1/simulations/'+run['simulation_id']).json()['data']
    assert persisted['history']==value['history'] and persisted['operations']==value['operations']


def create_second_sale(client):
    login(client,'seller')
    deal=post(client,'/deals',dict(template='sale',description='Ещё одна покупка')).json()['data']['deal_id']
    terms=json.loads((ROOT/'shared/examples/v0.2/sale.json').read_text())['terms']
    post(client,f'/deals/{deal}/messages',dict(message_id='m1',text=json.dumps({'terms':terms}),expected_version=1))
    prep=post(client,f'/deals/{deal}/prepare',dict(recipient_login='buyer',expected_version=1,initial_time='2026-12-01T00:00:00Z',confirmed_amounts={'amount_minor':terms['amount_minor']},accept_escrow=True)).json()['data']
    sig=dict(expected_version=1,dsl_sha256=prep['verification']['dsl_sha256'])
    post(client,f'/deals/{deal}/send',sig)
    login(client,'buyer'); legacy_second_signature(client,deal,sig)
    return deal,sig


def test_private_balances_on_start_get_event_and_idempotency(api):
    deal,sig=signed(api,'rental')
    post(api,'/wallet/topups',dict(amount_minor=10_000_000))
    buyer_id=api.get('/api/v1/me').json()['data']['user_id']
    started=post(api,f'/deals/{deal}/simulations',sig,key='private-start').json()['data']
    def private(run,owner):
        assert [w['party_id'] for w in run['state']['wallets']]==[owner]
        assert 'external_total_minor' not in run['state'] and 'state_id' not in run['state']
    private(started,buyer_id)
    assert started['viewer_role']=='payer' and started['viewer_party_id']==buyer_id
    private(post(api,f'/deals/{deal}/simulations',sig,key='private-start').json()['data'],buyer_id)
    changed=event(api,started,'advance_reserved',identifier='private-event',amount_minor=1_000_000).json()['data']
    private(changed,buyer_id)
    private(event(api,started,'advance_reserved',identifier='private-event',amount_minor=1_000_000).json()['data'],buyer_id)
    login(api,'seller'); post(api,'/wallet/topups',dict(amount_minor=123456))
    seller_id=api.get('/api/v1/me').json()['data']['user_id']
    viewed=api.get('/api/v1/simulations/'+started['simulation_id']).json()['data']
    private(viewed,seller_id)
    assert viewed['viewer_role']=='payee' and viewed['viewer_party_id']==seller_id
    assert viewed['state']['wallets'][0]['available_minor']==123456
    assert 'advance_capacity_minor' not in viewed and 'withdrawable_advance_minor' not in viewed
    assert not any(e['type'] in ('advance_reserved','advance_withdrawn') for e in viewed['allowed_events'])
    assert event(api,viewed,'advance_withdrawn',amount_minor=1).json()['error']['code']=='EVENT_NOT_ALLOWED'
    register(api,'stranger')
    assert api.get('/api/v1/simulations/'+started['simulation_id']).status_code==404


def test_advance_isolated_from_other_deal_and_finance_counts_it_once(api):
    deal,sig=signed(api,'rental')
    post(api,'/wallet/topups',dict(amount_minor=10_000_000))
    run=post(api,f'/deals/{deal}/simulations',sig).json()['data']
    run=event(api,run,'advance_reserved',amount_minor=5_000_000).json()['data']
    run=event(api,run,'apartment_handover_confirmed').json()['data']
    second,second_sig=create_second_sale(api)
    assert post(api,f'/deals/{second}/simulations',second_sig).json()['error']['code']=='INSUFFICIENT_FUNDS'
    finance=api.get('/api/v1/me/finance').json()['data']
    assert finance['available_minor']==0 and finance['reserved_minor']==7_500_000
    assert sorted(r['kind'] for r in finance['reserves'])==['advance','deposit']
    future=[e for e in finance['events'] if e['deal_id']==deal]
    assert [e['reserved_minor'] for e in future[:3]]==[2_500_000,2_500_000,0]
    # A partial return releases only the advance. Stale revisions cannot double withdraw.
    old=run
    response=event(api,old,'advance_withdrawn',identifier='return-once',amount_minor=4_500_000)
    assert response.status_code==200,response.text
    run=response.json()['data']
    assert event(api,old,'advance_withdrawn',identifier='return-once',amount_minor=4_500_000).json()['data']==run
    assert event(api,old,'advance_withdrawn',amount_minor=500_000).json()['error']['code']=='REVISION_CONFLICT'
    sale_response=post(api,f'/deals/{second}/simulations',second_sig)
    assert sale_response.status_code==201
    assert event(api,sale_response.json()['data'],'delivery_confirmed').status_code==200
    finance=api.get('/api/v1/me/finance').json()['data']
    assert finance['available_minor']==0
    assert sum(r['amount_minor'] for r in finance['reserves'] if r['deal_id']==deal)==3_000_000
    # Remaining partial advance combines with a top-up for the next rent.
    post(api,'/wallet/topups',dict(amount_minor=2_000_000))
    run=api.get('/api/v1/simulations/'+run['simulation_id']).json()['data']
    run=event(api,run,'advance_time',at='2027-01-01T00:00:00Z').json()['data']
    assert run['state']['payments'][1]['status']=='paid'
    finance=api.get('/api/v1/me/finance').json()['data']
    assert finance['available_minor']==0 and finance['reserved_minor']==2_500_000
    rows=api.get('/api/v1/me/ledger?limit=100').json()['data']['items']
    assert sum(r['reserved_delta'] for r in rows)==finance['reserved_minor']
    assert sum(r['available_delta'] for r in rows)==finance['available_minor']
    assert any(r['type']=='allocate' and r['reserved_delta']==0 for r in rows)


def test_concurrent_advance_withdrawal_cannot_spend_twice(api):
    from concurrent.futures import ThreadPoolExecutor
    deal,sig=signed(api,'rental')
    post(api,'/wallet/topups',dict(amount_minor=10_000_000))
    run=post(api,f'/deals/{deal}/simulations',sig).json()['data']
    run=event(api,run,'advance_reserved',amount_minor=5_000_000).json()['data']
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses=list(pool.map(lambda _: event(api,run,'advance_withdrawn',amount_minor=5_000_000),range(2)))
    assert sorted(r.status_code for r in responses)==[200,409]
    finance=api.get('/api/v1/me/finance').json()['data']
    assert finance['available_minor']==5_000_000 and finance['reserved_minor']==5_000_000


def test_legacy_cached_run_response_is_sanitized(api):
    service=api.app.state.service
    legacy={'state':{'wallets':[{'party_id':'payer','available_minor':100},{'party_id':'payee','available_minor':999}],
                     'external_total_minor':1099,'state_id':'private-hash','reserves':[]},'advance_capacity_minor':100}
    view=service.public_run(legacy,'payer')
    assert len(view['state']['wallets'])==1 and 'external_total_minor' not in view['state']
    assert len(legacy['state']['wallets'])==2


def test_zero_deposit_rental_can_add_advance_after_handover(api):
    deal,sig=signed(api,'rental',deposit_minor=0)
    post(api,'/wallet/topups',dict(amount_minor=10_000_000))
    run=post(api,f'/deals/{deal}/simulations',sig).json()['data']
    payer=api.get('/api/v1/me').json()['data']['user_id']
    run=event(api,run,'apartment_handover_confirmed').json()['data']
    view=api.get('/api/v1/simulations/'+run['simulation_id']).json()['data']
    assert view['state']['reserves']==[] and view['advance_capacity_minor']==12_500_000
    assert view['state']['wallets'][0]['party_id']==payer
    assert 'payer_party_id' not in view
    added=event(api,view,'advance_reserved',amount_minor=5_000_000)
    assert added.status_code==200,added.text
    payments=added.json()['data']['state']['payments']
    assert [p['advance_covered_minor'] for p in payments[:4]]==[0,2_500_000,2_500_000,0]


@pytest.mark.parametrize('failure',[ValueError('bad response'),RuntimeError('provider unavailable')])
def test_interview_failures_stay_in_chat_and_never_accept_unparsed_changes(database_url,failure):
 from backend.ai_adapter import FixtureAi
 class FailingAi(FixtureAi):
  broken=True
  async def interview(self,history,draft):
   if self.broken:raise failure
   return await super().interview(history,draft)
 adapter=FailingAi()
 with TestClient(create_app(database_url,ai=adapter),headers=ORIGIN) as client:
  register(client,'recovery_owner')
  deal=post(client,'/deals',dict(template='rental',description='Аренда')) .json()['data']
  path='/deals/'+deal['deal_id']+'/messages'
  body=dict(message_id='failed',expected_version=1,text='не выбрал, расскажи какие есть')
  response=post(client,path,body)
  assert response.status_code==200,response.text
  result=response.json()['data']
  assert not result['ready_for_generation'] and result['terms']=={}
  assert 'условия не изменены' in result['assistant_message']
  expected='unparsed' if isinstance(failure,ValueError) else 'unavailable'
  assert result['interview_recovery']==expected
  if expected=='unparsed':assert 'своими словами' in result['assistant_message'] and 'Это только пример' in result['assistant_message']
  else:assert 'недоступен' in result['assistant_message']
  saved=client.get('/api/v1/deals/'+deal['deal_id']).json()['data']
  assert saved['messages']==[dict(role='user',content=body['text']),dict(role='assistant',content=result['assistant_message'])]
  post(client,path,body)
  assert len(client.get('/api/v1/deals/'+deal['deal_id']).json()['data']['messages'])==2
  adapter.broken=False
  valid=post(client,path,dict(message_id='corrected',expected_version=1,text=json.dumps({'terms':{'subject':'Квартира'}})))
  assert valid.status_code==200
  saved=client.get('/api/v1/deals/'+deal['deal_id']).json()['data']
  assert saved['terms']=={'subject':'Квартира'} and saved['interview_recovery'] is None


def test_ledger_newest_first_with_stable_cursor_when_virtual_time_is_equal(api):
 register(api,'history_owner')
 for amount in (100,200,300,400,500):
  assert post(api,'/wallet/topups',dict(amount_minor=amount)).status_code==200
 amounts=[];cursor='';ids=[]
 while True:
  page=api.get('/api/v1/me/ledger?limit=2'+('&cursor='+cursor if cursor else '')).json()['data']
  amounts.extend(row['amount_minor'] for row in page['items']);ids.extend(row['id'] for row in page['items'])
  cursor=page['next_cursor']
  if not cursor:break
 assert amounts==[500,400,300,200,100]
 assert len(set(ids))==5



def test_execution_operations_keep_event_revision_even_when_all_times_are_equal(api):
 deal,sig=signed(api)
 post(api,'/wallet/topups',dict(amount_minor=4_500_000))
 run=post(api,f'/deals/{deal}/simulations',sig).json()['data']
 reserved=run['operations'][0]
 assert reserved['type']=='freeze' and reserved['revision']==0
 run=event(api,run,'dispute_opened').json()['data']
 run=event(api,run,'dispute_resolution_proposed',recipient_role='payer').json()['data']
 login(api,'seller')
 run=event(api,run,'dispute_resolution_approved').json()['data']
 refund=next(op for op in run['operations'] if op['type']=='refund')
 dispute=next(h for h in run['history'] if h['type']=='disputed')
 assert reserved['virtual_time']==dispute['virtual_time']==refund['virtual_time']
 assert reserved['revision']<dispute['revision']<refund['revision']
 assert run['operations'][0]['type']=='refund'

def test_notifications_follow_signed_contract_and_read_is_private(api):
    deal,signature=prepared(api,'rental')
    r=post(api,f'/deals/{deal}/send',signature);assert r.status_code==200,r.text
    login(api,'buyer')
    r=api.get('/api/v1/me/notifications');assert r.status_code==200,r.text
    offer=next(i for i in r.json()['data']['items'] if i['id'].startswith('offer:'))
    assert offer['read'] is False
    assert post(api,'/me/notifications/read',{'ids':[offer['id']]}).status_code==200
    assert next(i for i in api.get('/api/v1/me/notifications').json()['data']['items'] if i['id']==offer['id'])['read'] is True
    assert legacy_second_signature(api,deal,signature)['status']=='ready'
    r=api.get('/api/v1/me/notifications');assert r.status_code==200,r.text
    login(api,'seller')
    assert all(i['id']!=offer['id'] for i in api.get('/api/v1/me/notifications').json()['data']['items'])
