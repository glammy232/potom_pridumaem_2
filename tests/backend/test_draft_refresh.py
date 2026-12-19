import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import pytest
from fastapi.testclient import TestClient
from backend.app import create_app
from backend.storage import DRAFT_REFRESH
from backend.draft_refresh import DraftRefresh
from test_marketplace_api import post, account, photo, ORIGIN

@pytest.fixture
def scenario(database_url, tmp_path, monkeypatch):
    monkeypatch.setenv('MARKETPLACE_UPLOAD_DIR', str(tmp_path/'images'))
    app = create_app(database_url)
    with TestClient(app) as seller, TestClient(app) as buyer:
        sid=account(seller,'refresh_seller')['user_id'];bid=account(buyer,'refresh_buyer')['user_id']
        listing_body=dict(template='sale',title='Ноутбук с зарядкой',description='Ноутбук и зарядное устройство, продажа после проверки.',amountRub='45000',city='Екатеринбург',status='published',photos=[photo()])
        listing=post(seller,'/listings/save',listing_body).json()['data']
        cid=post(buyer,f"/listings/{listing['id']}/conversation",{}).json()['data']['id']
        post(buyer,f'/conversations/{cid}/messages',{'client_message_id':'start','text':'Куплю за 42000 рублей'})
        post(seller,f'/conversations/{cid}/messages',{'client_message_id':'agree','text':'Согласен на 42000 рублей'})
        did=post(buyer,f'/conversations/{cid}/draft',{}).json()['data']['deal_id']
        with app.state.store.transaction() as db:
            d=app.state.service.deal(db,did,bid,owner=True)
            d['terms']={'subject':'Ноутбук с зарядкой','amount_minor':4200000}
            app.state.service.save(db,d,terms_origin='chat_extraction')
        yield dict(app=app,buyer=buyer,seller=seller,bid=bid,sid=sid,cid=cid,did=did,listing=listing,listing_body=listing_body)

def get(s):
    return s['buyer'].get(f"/api/v1/deals/{s['did']}/context-status").json()['data']

def terms(s):
    return s['buyer'].get('/api/v1/deals/'+s['did']).json()['data']

def agreed(payload):
    messages=payload.sources.messages
    return dict(schema_version='chat-contract-extraction.v1',source_hash=payload.sources.source_hash,template='sale',
        scenario_id='sale.used-electronics',scenario_version=1,
        fields={'amount_minor':{'value':4100000,'status':'agreed','evidence':[dict(source='message',id=m['id'],quote=m['text']) for m in messages[-2:]],'alternatives':[]}},
        next_question={'field':'confirmation_deadline_at','text':'До какого времени подтвердите получение?'})

async def extractor(payload): return agreed(payload)

def new_agreement(s):
    post(s['buyer'],f"/conversations/{s['cid']}/messages",{'client_message_id':'new-offer','text':'Предлагаю 41000 рублей'})
    post(s['seller'],f"/conversations/{s['cid']}/messages",{'client_message_id':'new-yes','text':'Согласен на 41000 рублей'})

def preview(s,key='preview-one'):
    return s['buyer'].post(f"/api/v1/deals/{s['did']}/refresh-preview",json={'expected_revision':get(s)['draft_revision']},headers={**ORIGIN,'Idempotency-Key':key})

def apply(s,p,fields=None,key='apply-one'):
    return s['buyer'].post(f"/api/v1/deals/{s['did']}/refresh-apply",json={'preview_id':p['preview_id'],'expected_revision':p['base_draft_revision'],'selected_fields':['amount_minor'] if fields is None else fields},headers={**ORIGIN,'Idempotency-Key':key})

def test_preview_apply_and_provenance_are_private_and_idempotent(scenario):
    s=scenario;s['app'].state.chat_extractor=extractor
    assert not get(s)['has_updates']
    new_agreement(s);before=terms(s)
    assert get(s)['has_new_messages']
    p=preview(s);assert p.status_code==200,p.text
    p=p.json()['data'];assert terms(s)['terms']==before['terms']
    assert get(s)['latest_preview']['preview_id']==p['preview_id']
    assert preview(s).json()['data']['preview_id']==p['preview_id']
    for suffix in ['context-status','refresh-preview','refresh-apply','refresh-dismiss']:
        path=f"/api/v1/deals/{s['did']}/{suffix}"
        r=s['seller'].get(path) if suffix=='context-status' else post(s['seller'],f"/deals/{s['did']}/{suffix}",{'expected_revision':1} if suffix=='refresh-preview' else {'preview_id':p['preview_id'],'expected_revision':p['base_draft_revision'],'selected_fields':[]} if suffix=='refresh-apply' else {'notification_key':get(s)['notification_key']})
        assert r.status_code==404,r.text
    r=apply(s,p);assert r.status_code==200,r.text
    value=r.json()['data'];assert value['terms']['amount_minor']==4100000
    assert value['draft_revision']==p['base_draft_revision']+1
    assert value['field_provenance']['amount_minor']['origin']=='chat_extraction'
    assert len(value['field_provenance']['amount_minor']['evidence'])==2
    with s['app'].state.store.transaction() as db:
        history=s['app'].state.store.get(db,f"draft-revision:{s['did']}:{value['draft_revision']}")
        assert history['terms']['amount_minor']==4100000
        assert history['field_provenance']['amount_minor']['extraction_id']==p['preview_id']
    assert apply(s,p).json()['data']==value
    assert apply(s,p,fields=[]).status_code==409
    assert not get(s)['has_updates']


def test_dismiss_is_snapshot_specific_and_initial_sources_remain_frozen(scenario):
    s=scenario;new_agreement(s);status=get(s)
    body={'notification_key':status['notification_key']};path=f"/deals/{s['did']}/refresh-dismiss"
    r=post(s['buyer'],path,body);assert r.status_code==200
    assert not get(s)['has_updates'];assert get(s)['has_new_messages']
    post(s['seller'],f"/conversations/{s['cid']}/messages",{'client_message_id':'later','text':'Ещё добавлю сумку'})
    assert get(s)['has_updates']
    assert post(s['buyer'],path,body).status_code==409
    assert get(s)['applied_source_max_seq']==2


def test_manual_changes_require_explicit_selection_and_revision_guard(scenario):
    s=scenario;s['app'].state.chat_extractor=extractor;new_agreement(s)
    with s['app'].state.store.transaction() as db:
        d=s['app'].state.service.deal(db,s['did'],s['bid'],owner=True);d['terms']['amount_minor']=4300000;s['app'].state.service.save(db,d)
    p=preview(s).json()['data'];assert p['changes'][0]['current_origin']=='manual'
    assert apply(s,p,fields=[]).status_code==200
    assert terms(s)['terms']['amount_minor']==4300000
    p=preview(s,key='preview-two').json()['data']
    with s['app'].state.store.transaction() as db:
        d=s['app'].state.service.deal(db,s['did'],s['bid'],owner=True);d['terms']['subject']='Ручное название';s['app'].state.service.save(db,d)
    assert apply(s,p).status_code==409
    assert terms(s)['terms']['subject']=='Ручное название'


def test_messages_arriving_during_analysis_remain_new(scenario):
    s=scenario;new_agreement(s)
    async def with_new_message(payload):
        from backend.marketplace_storage import MarketplaceStorage
        MarketplaceStorage(s['app'].state.store).send_message(s['sid'],s['cid'],'in-flight','Ещё одно сообщение')
        return agreed(payload)
    s['app'].state.chat_extractor=with_new_message
    p=preview(s);assert p.status_code==200,p.text
    p=p.json()['data'];assert get(s)['has_updates']
    assert apply(s,p).status_code==200
    assert get(s)['has_new_messages'] and get(s)['has_updates']


@pytest.mark.parametrize('bad', ['fake_quote','one_speaker','extra_field','wrong_hash','invalid_money'])
def test_untrusted_or_invalid_model_response_never_changes_terms(scenario,bad):
    s=scenario;new_agreement(s);before=terms(s)
    async def invalid(payload):
        value=agreed(payload)
        field=value['fields']['amount_minor']
        if bad=='fake_quote':field['evidence'][0]['quote']='Не существующая цитата'
        if bad=='one_speaker':field['evidence']=field['evidence'][:1]
        if bad=='extra_field':value['fields']['creator_id']=deepcopy(field)
        if bad=='wrong_hash':value['source_hash']='0'*64
        if bad=='invalid_money':field['value']=-1
        return value
    s['app'].state.chat_extractor=invalid
    r=preview(s);assert r.status_code==503,r.text
    assert terms(s)['terms']==before['terms']
    assert get(s)['has_updates']


def test_listing_revision_and_system_events_have_distinct_behavior(scenario):
    s=scenario;assert not get(s)['has_updates']
    with s['app'].state.store.transaction() as db:
        from backend.marketplace_api import record_contract_event
        d=s['app'].state.service.deal(db,s['did'],s['bid'],owner=True)
        record_contract_event(db,s['app'].state.store,{**d,'recipient_id':s['sid']})
    assert not get(s)['has_updates']
    listing=s['listing'];body={**s['listing_body'],'id':listing['id'],'revision':listing['revision'],'title':'Новое название ноутбука','photos':[{'data':listing['photos'][0]['src']}]}
    assert post(s['seller'],'/listings/save',body).status_code==200
    status=get(s);assert status['listing_changed'] and not status['has_new_messages'] and status['has_updates']


def test_absent_adapter_and_sent_deal_are_explicitly_blocked(scenario):
    s=scenario;new_agreement(s)
    assert not get(s)['extractor_available']
    assert preview(s).status_code==503
    s['app'].state.chat_extractor=extractor
    p=preview(s).json()['data']
    with s['app'].state.store.transaction() as db:
        d=s['app'].state.service.deal(db,s['did'],s['bid'],owner=True);d['sent_at']='2026-12-11T00:00:00Z';s['app'].state.service.save(db,d)
    assert not get(s)['can_refresh']
    assert apply(s,p).status_code==409


def test_expired_preview_and_changed_idempotency_payload(scenario):
    s=scenario;s['app'].state.chat_extractor=extractor;new_agreement(s)
    p=preview(s).json()['data']
    with s['app'].state.store.transaction() as db:
        db.execute(DRAFT_REFRESH['preview'].update().where(DRAFT_REFRESH['preview'].c.id==p['preview_id']).values(expires_at=datetime.now(timezone.utc)-timedelta(seconds=1)))
    assert apply(s,p).status_code==409


def test_no_changes_acknowledges_analysis_without_applying_sources(scenario):
    s=scenario;new_agreement(s)
    async def no_change(payload):
        value=agreed(payload);value['fields']['amount_minor']['value']=4200000;return value
    s['app'].state.chat_extractor=no_change
    p=preview(s).json()['data'];assert p['changes']==[]
    before=terms(s)['draft_revision'];assert apply(s,p,fields=[]).status_code==200
    assert terms(s)['draft_revision']==before
    assert get(s)['applied_source_max_seq']==2
    assert get(s)['analyzed_source_max_seq']==4

@pytest.mark.parametrize('status', ['proposed','listing_only','conflict'])
def test_unagreed_fields_cannot_be_applied(scenario,status):
    s=scenario;new_agreement(s)
    async def unagreed(payload):
        value=agreed(payload);f=value['fields']['amount_minor'];f['status']=status
        if status=='proposed':f['evidence']=f['evidence'][:1]
        if status=='listing_only':
            f['value']=4500000;f['evidence']=[dict(source='listing',id=payload.sources.listing['id'],revision=payload.sources.listing['revision'],quote='4500000')]
        return value
    s['app'].state.chat_extractor=unagreed
    p=preview(s);assert p.status_code==200,p.text
    p=p.json()['data'];assert not p['changes'][0]['selectable']
    assert apply(s,p).status_code==422
    assert terms(s)['terms']['amount_minor']==4200000


def test_manual_edit_during_extraction_marks_preview_failed(scenario):
    s=scenario;new_agreement(s)
    async def editing(payload):
        with s['app'].state.store.transaction() as db:
            d=s['app'].state.service.deal(db,s['did'],s['bid'],owner=True)
            d['terms']['subject']='Ручная правка во время анализа';s['app'].state.service.save(db,d)
        return agreed(payload)
    s['app'].state.chat_extractor=editing
    assert preview(s).status_code==409
    assert terms(s)['terms']['subject']=='Ручная правка во время анализа'
    r=s['buyer'].post(f"/api/v1/deals/{s['did']}/refresh-preview",json={'expected_revision':terms(s)['draft_revision']-1},headers={**ORIGIN,'Idempotency-Key':'preview-one'})
    assert r.status_code==503


def test_incomplete_history_is_explicit_and_never_sent_to_model(scenario,monkeypatch):
    s=scenario;new_agreement(s)
    monkeypatch.setattr('backend.draft_refresh.MAX_SOURCE_MESSAGES',2)
    s['app'].state.chat_extractor=extractor
    assert not get(s)['source_complete'] and not get(s)['can_refresh']
    r=preview(s);assert r.status_code==422
    assert r.json()['error']['code']=='SOURCE_INCOMPLETE'


def test_rental_cross_field_order_is_validated_when_applying(scenario):
    s=scenario;new_agreement(s)
    with s['app'].state.store.transaction() as db:
        d=s['app'].state.service.deal(db,s['did'],s['bid'],owner=True)
        d['template']='rental';d['terms']={'subject':'Инструмент','starts_at':'2027-01-01T00:00:00Z','handover_deadline_at':'2027-01-02T00:00:00Z','ends_at_exclusive':'2027-02-01T00:00:00Z'}
        s['app'].state.service.save(db,d)
    async def rental(payload):
        value=agreed(payload);value['template']='rental';value['scenario_id']='rental.equipment'
        value['fields']={'ends_at_exclusive':{'value':'2026-12-01T00:00:00Z','status':'agreed','evidence':value['fields']['amount_minor']['evidence']}}
        value['next_question']={'field':'monthly_amount_minor','text':'Какая плата за месяц?'}
        return value
    s['app'].state.chat_extractor=rental
    p=preview(s).json()['data']
    assert apply(s,p,fields=['ends_at_exclusive']).status_code==422
    assert terms(s)['terms']['ends_at_exclusive']=='2027-02-01T00:00:00Z'


def test_0006_downgrade_refuses_private_history_loss(scenario,database_url):
    from alembic import command
    from alembic.config import Config
    from conftest import ROOT
    s=scenario;get(s)
    config=Config(str(ROOT/'alembic.ini'));config.attributes['database_url']=database_url
    with pytest.raises(RuntimeError,match='Cannot discard'):
        command.downgrade(config,'0005')
    assert get(s)['draft_revision']==terms(s)['draft_revision']


@pytest.mark.parametrize('template',['sale','rental','service'])
def test_shared_extraction_contract_fixtures_are_valid(template):
    import json
    from conftest import ROOT
    from backend.draft_refresh_models import ExtractionInput, ExtractionResult
    fixture=json.loads((ROOT/'shared/examples/chat-extraction-v1'/f'{template}.json').read_text())
    payload=ExtractionInput.model_validate(fixture['input'])
    result=ExtractionResult.model_validate(fixture['expected'])
    assert payload.sources.source_hash==result.source_hash
    assert payload.trusted_context['template']==result.template
    from backend.draft_refresh import digest
    source=payload.sources.model_dump();saved=source.pop('source_hash')
    assert digest(source)==saved


class StructuredTransport:
    def __init__(self):self.calls=[]
    async def complete(self, *, role, system, user):
        import json
        p=json.loads(user);self.calls.append(p)
        fields={f:dict(value=None,status='missing',evidence=[],alternatives=[]) for f in p['trusted_context']['allowed_fields']}
        messages=p['sources']['messages']
        fields['amount_minor']=dict(value=4100000,status='agreed',alternatives=[],evidence=[dict(source='message',id=m['id'],seq=m['seq'],quote=m['text'][:500]) for m in messages[-2:]])
        return json.dumps(dict(schema_version='chat-contract-extraction.v1',source_hash=p['sources']['source_hash'],template='sale',scenario_id=None,scenario_version=None,
            fields=fields,unsupported_conditions=[],next_question=dict(field='confirmation_deadline_at',text='До какого времени подтвердите получение?')),ensure_ascii=False)


def test_dima_adapter_bridges_db_snapshot_to_refresh(scenario):
    from backend.chat_extraction_adapter import BackendChatExtractor
    s=scenario;new_agreement(s);transport=StructuredTransport()
    s['app'].state.chat_extractor=BackendChatExtractor(transport)
    p=preview(s);assert p.status_code==200,p.text
    p=p.json()['data'];assert apply(s,p).status_code==200
    assert transport.calls[0]['mode']=='refresh_preview'
    assert transport.calls[0]['sources']['listing']['city']=='Екатеринбург'
    assert 'city_id' not in transport.calls[0]['sources']['listing']
    assert transport.calls[0]['current_draft']['field_revisions']
    with s['app'].state.store.transaction() as db:
        runtime=s['app'].state.store.get(db,'refresh-runtime:'+p['preview_id'])
        assert runtime['metadata']['scenarios']=='published_only'
        assert len(runtime['metadata']['prompt_version'])==64
    assert terms(s)['terms']['amount_minor']==4100000


def test_dima_adapter_is_used_for_initial_private_draft(scenario):
    from backend.chat_extraction_adapter import BackendChatExtractor
    s=scenario;new_agreement(s);transport=StructuredTransport();s['app'].state.chat_extractor=BackendChatExtractor(transport)
    # The other participant has an independent private session in the same human chat.
    r=post(s['seller'],f"/conversations/{s['cid']}/draft",{})
    assert r.status_code==200,r.text
    did=r.json()['data']['deal_id']
    d=s['seller'].get('/api/v1/deals/'+did).json()['data']
    assert transport.calls[0]['mode']=='initial'
    assert d['terms']['amount_minor']==4100000
    assert d['field_provenance']['amount_minor']['evidence'][0]['seq']==3
    assert d['extraction_candidates']['scenario_id'] is None
    with s['app'].state.store.transaction() as db:
        runtime=s['app'].state.store.get(db,'initial-extraction-runtime:'+did)
        assert runtime['owner_id']==s['sid']
    assert s['buyer'].get('/api/v1/deals/'+did).status_code==404


def test_same_value_can_gain_verified_chat_provenance(scenario):
    s=scenario
    with s['app'].state.store.transaction() as db:
        d=s['app'].state.service.deal(db,s['did'],s['bid'],owner=True)
        revision=d['draft_revision'];value=d['terms']['subject']
        d['field_provenance']['subject']={'origin':'chat_extraction','source_hash':'a'*64,'evidence':[{'source':'message','id':'proof','seq':1,'quote':'Ноутбук'}]}
        s['app'].state.service.save(db,d,terms_origin='chat_extraction')
    d=terms(s)
    assert d['terms']['subject']==value
    assert d['field_provenance']['subject']['source_hash']=='a'*64
    assert d['draft_revision']==revision+1

def test_completed_sale_archives_listing_but_keeps_chat(scenario):
    s=scenario
    with s['app'].state.store.transaction() as db:
        d=s['app'].state.store.get(db,'deal:'+s['did'])
        d['status']='completed'
        s['app'].state.service.save(db,d)
    state=s['seller'].get('/api/v1/marketplace/state').json()['data']
    assert next(l for l in state['listings'] if l['id']==s['listing']['id'])['status']=='archived'
    assert state['conversations'][0]['messages']

def test_provider_refusal_has_clear_error_and_keeps_draft(scenario):
    from ai_adapter.extraction import ExtractionRefused
    s=scenario
    async def refused(payload):raise ExtractionRefused('Provider declined extraction')
    s['app'].state.chat_extractor=refused
    before=deepcopy(terms(s)['terms'])
    r=preview(s)
    assert r.status_code==422,r.text
    assert r.json()['error']['code']=='EXTRACTION_REFUSED'
    assert terms(s)['terms']==before

def test_bridge_recovers_explicit_price_after_model_refusal(scenario):
    from backend.chat_extraction_adapter import BackendChatExtractor
    s=scenario
    class Refused:
        async def complete(self,**kwargs):return 'Разговоры на чувствительные темы могут быть ограничены.'
    s['app'].state.chat_extractor=BackendChatExtractor(Refused())
    new_agreement(s)
    r=preview(s);assert r.status_code==200,r.text
    p=r.json()['data']
    assert p['result']['extraction_method']=='explicit_facts'
    price=next(c for c in p['changes'] if c['field']=='amount_minor')
    assert price['selectable'] and price['candidate_value']==4100000
    before=terms(s)['terms']['amount_minor']
    assert before==4200000
    r=apply(s,p);assert r.status_code==200,r.text
    assert terms(s)['terms']['amount_minor']==4100000

@pytest.mark.parametrize('status', ['agreed','proposed','listing_only'])
def test_unchanged_candidates_are_not_presented_as_changes(status):
    from types import SimpleNamespace
    from backend.draft_refresh_models import ExtractionResult
    result=ExtractionResult.model_validate(dict(schema_version='chat-contract-extraction.v1',source_hash='a'*64,template='sale',scenario_id='sale.used-electronics',scenario_version=1,fields={'subject':dict(value='Телефон',status=status,evidence=[],alternatives=[])}))
    assert DraftRefresh.changes(None, {'terms':{'subject':'Телефон'}},result)==[]


def test_sent_contract_card_has_same_author_for_both_viewers(scenario):
    from backend.marketplace_api import record_contract_event

    s = scenario
    store = s['app'].state.store
    with store.transaction() as db:
        deal = store.get(db, 'deal:' + s['did'])
        deal = {**deal, 'recipient_id': s['sid']}
        record_contract_event(db, store, deal)

    for client in (s['buyer'], s['seller']):
        state = client.get('/api/v1/marketplace/state').json()['data']
        conversation = next(c for c in state['conversations'] if c['id'] == s['cid'])
        card, = (m for m in conversation['messages'] if m['kind'] == 'contract')
        assert card['contractSenderId'] == s['bid']
        assert card['senderId'] is None
        assert not card['readByPeer']
        assert all('contractSenderId' not in m for m in conversation['messages'] if m['kind'] == 'text')
