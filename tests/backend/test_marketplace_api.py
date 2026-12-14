import base64,io
from fastapi.testclient import TestClient
from PIL import Image
from backend.app import create_app
ORIGIN={'origin':'http://localhost:5173'}

def photo():
    b=io.BytesIO();Image.new('RGB',(30,30),'green').save(b,'PNG')
    return {'data':'data:image/png;base64,'+base64.b64encode(b.getvalue()).decode(),'name':'sample.png'}

def post(client,path,body):
    return client.post('/api/v1'+path,json=body,headers={**ORIGIN,'Idempotency-Key':__import__('uuid').uuid4().hex})

def account(client,login):
    r=post(client,'/auth/register',{'login':login,'password':'TestPassword2026!','full_name':'Иванов Иван'})
    assert r.status_code==201,r.text
    return r.json()['data']

def test_two_accounts_listing_chat_private_draft_and_edit(database_url,tmp_path,monkeypatch):
    monkeypatch.setenv('MARKETPLACE_UPLOAD_DIR',str(tmp_path/'uploads'))
    app=create_app(database_url)
    with TestClient(app) as seller:
        account(seller,'seller_local')
        buyer=TestClient(app);account(buyer,'buyer_local')
        body=dict(template='sale',title='Ноутбук Lenovo',description='Ноутбук в хорошем состоянии, комплект с зарядкой.',amountRub='45000',priceFrom=False,city='Екатеринбург',location='Центр',serviceMode='local',status='published',photos=[photo()])
        r=post(seller,'/listings/save',body);assert r.status_code==200,r.text
        listing=r.json()['data'];lid=listing['id']
        assert buyer.get('/api/v1/marketplace/state').json()['data']['listings'][0]['id']==lid
        c=post(buyer,f'/listings/{lid}/conversation',{}).json()['data'];cid=c['id']
        r=post(buyer,f'/conversations/{cid}/messages',{'client_message_id':'same','text':'Предлагаю 42000 рублей'});assert r.status_code==200,r.text
        assert post(buyer,f'/conversations/{cid}/messages',{'client_message_id':'same','text':'Предлагаю 42000 рублей'}).json()['data']['id']==r.json()['data']['id']
        assert buyer.get('/api/v1/marketplace/state').json()['data']['conversations'][0]['unread']==0
        assert seller.get('/api/v1/marketplace/state').json()['data']['conversations'][0]['unread']==1
        post(seller,f'/conversations/{cid}/messages',{'client_message_id':'agreed','text':'Согласен, продаю за 42000 рублей'})
        r=post(buyer,f'/conversations/{cid}/draft',{});assert r.status_code==200,r.text
        did=r.json()['data']['deal_id']
        assert seller.get('/api/v1/deals/'+did).status_code==404
        assert post(buyer,f'/conversations/{cid}/draft',{}).json()['data']['deal_id']==did
        assert seller.get('/api/v1/marketplace/state').json()['data']['conversations'][0]['contract'] is None
        assert len(buyer.get('/api/v1/marketplace/state').json()['data']['conversations'][0]['messages'])==2
        edit={**body,'id':lid,'revision':listing['revision'],'title':'Ноутбук Lenovo с чехлом','photos':[{'data':listing['photos'][0]['src'],'name':'kept.jpg'}]}
        r=post(seller,'/listings/save',edit);assert r.status_code==200,r.text
        assert r.json()['data']['status']=='published'
        assert buyer.get(listing['photos'][0]['src']).status_code==200
        assert post(buyer,'/listings/save',edit).status_code in (404,409)
        assert post(seller,'/listings/save',edit).status_code==409

def test_failed_publish_rolls_back_existing_publication(database_url,tmp_path,monkeypatch):
    monkeypatch.setenv('MARKETPLACE_UPLOAD_DIR',str(tmp_path/'uploads'))
    with TestClient(create_app(database_url)) as client:
        account(client,'seller_rollback')
        body=dict(template='sale',title='Ноутбук Lenovo',description='Ноутбук в хорошем состоянии, комплект с зарядкой.',amountRub='45000',city='Екатеринбург',status='published',photos=[photo()])
        first=post(client,'/listings/save',body).json()['data']
        invalid={**body,'id':first['id'],'revision':first['revision'],'city':'','photos':[{'data':first['photos'][0]['src']}]}
        assert post(client,'/listings/save',invalid).status_code==422
        result=client.get('/api/v1/marketplace/state').json()['data']['listings'][0]
        assert result['status']=='published' and result['revision']==first['revision']

def test_delete_and_hide_preserve_other_participant_history(database_url,tmp_path,monkeypatch):
    monkeypatch.setenv('MARKETPLACE_UPLOAD_DIR',str(tmp_path/'uploads'))
    app=create_app(database_url)
    with TestClient(app) as seller, TestClient(app) as buyer, TestClient(app) as stranger:
        account(seller,'seller_remove');account(buyer,'buyer_remove');account(stranger,'outsider_remove')
        body=dict(template='sale',title='Товар для продажи',description='Описание товара в хорошем состоянии.',amountRub='45000',city='Екатеринбург',status='published',photos=[photo()])
        listing=post(seller,'/listings/save',body).json()['data'];lid=listing['id']
        cid=post(buyer,f'/listings/{lid}/conversation',{}).json()['data']['id']
        assert post(stranger,f'/listings/{lid}/delete',{}).status_code==404
        assert post(stranger,f'/conversations/{cid}/hide',{}).status_code==404
        assert post(buyer,f'/conversations/{cid}/hide',{}).status_code==200
        assert not buyer.get('/api/v1/marketplace/state').json()['data']['conversations']
        assert seller.get('/api/v1/marketplace/state').json()['data']['conversations']
        assert post(seller,f'/conversations/{cid}/messages',{'client_message_id':'new','text':'Ещё актуально'}).status_code==200
        assert buyer.get('/api/v1/marketplace/state').json()['data']['conversations']
        assert post(seller,f'/listings/{lid}/delete',{}).status_code==200
        assert not seller.get('/api/v1/marketplace/state').json()['data']['listings']
        assert not buyer.get('/api/v1/marketplace/state').json()['data']['listings']
        assert len(buyer.get('/api/v1/marketplace/state').json()['data']['conversations'][0]['messages'])==1
        assert post(buyer,f'/listings/{lid}/conversation',{}).status_code==404


def test_notification_empty_feed_and_scoped_read(database_url):
    app=create_app(database_url)
    with TestClient(app) as client:
        assert client.get('/api/v1/me/notifications').status_code==401
        account(client,'notice_user')
        r=client.get('/api/v1/me/notifications');assert r.status_code==200,r.text
        assert r.json()['data']=={'items':[],'unread':0}
        assert post(client,'/me/notifications/read',{'ids':['foreign']}).status_code==200

def test_notification_reminder_14_days_and_stable_ack(database_url,monkeypatch):
    app=create_app(database_url)
    with TestClient(app) as client:
        account(client,'reminder_user')
        monkeypatch.setattr(app.state.service,'finance',lambda db,user:dict(as_of='2026-12-01T00:00:00Z',events=[dict(id='rent:1',deal_id='rent',due_at='2026-12-15T00:00:00Z',blocked=False,conditional=False,title='Аренда студии'),dict(id='rent:2',deal_id='rent',due_at='2026-12-16T00:00:00Z',blocked=False,conditional=False,title='Рано напоминать')]))
        r=client.get('/api/v1/me/notifications');assert r.status_code==200,r.text
        items=r.json()['data']['items'];assert len(items)==1 and items[0]['title']=='Предстоящая оплата'
        assert post(client,'/me/notifications/read',{'ids':[items[0]['id']]}).status_code==200
        assert client.get('/api/v1/me/notifications').json()['data']['unread']==0

def test_delete_chat_for_both_clears_display_but_preserves_source_history(database_url,tmp_path,monkeypatch):
    monkeypatch.setenv('MARKETPLACE_UPLOAD_DIR',str(tmp_path/'uploads'))
    app=create_app(database_url)
    with TestClient(app) as seller,TestClient(app) as buyer,TestClient(app) as outsider:
        account(seller,'both_seller');account(buyer,'both_buyer');account(outsider,'both_outsider')
        listing=post(seller,'/listings/save',dict(template='sale',title='Товар для продажи',description='Описание товара в хорошем состоянии.',amountRub='45000',city='Екатеринбург',status='published',photos=[photo()])).json()['data']
        cid=post(buyer,f"/listings/{listing['id']}/conversation",{}).json()['data']['id']
        assert post(seller,f'/conversations/{cid}/messages',{'client_message_id':'old','text':'Предыдущая договорённость'}).status_code==200
        assert post(outsider,f'/conversations/{cid}/hide',{'scope':'both'}).status_code==404
        assert post(buyer,f'/conversations/{cid}/hide',{'scope':'invalid'}).status_code==422
        assert post(buyer,f'/conversations/{cid}/hide',{'scope':'both'}).status_code==200
        for client in (seller,buyer):assert not client.get('/api/v1/marketplace/state').json()['data']['conversations']
        assert post(seller,f'/conversations/{cid}/messages',{'client_message_id':'new','text':'Новое обсуждение'}).status_code==200
        for client in (seller,buyer):
            c=client.get('/api/v1/marketplace/state').json()['data']['conversations'][0]
            assert [m['text'] for m in c['messages']]==['Новое обсуждение']
            assert c['unread']<=1
        from backend.marketplace_storage import MarketplaceStorage
        sid=seller.get('/api/v1/me').json()['data']['user_id']
        assert len(MarketplaceStorage(app.state.store).list_messages(sid,cid))==2
        assert post(buyer,f'/conversations/{cid}/hide',{'scope':'self'}).status_code==200
        assert seller.get('/api/v1/marketplace/state').json()['data']['conversations']
        assert post(buyer,f"/listings/{listing['id']}/conversation",{}).status_code==200
        assert not buyer.get('/api/v1/marketplace/state').json()['data']['conversations'][0]['messages']

def test_publish_without_photo(database_url,tmp_path,monkeypatch):
    monkeypatch.setenv('MARKETPLACE_UPLOAD_DIR',str(tmp_path/'uploads'))
    app=create_app(database_url)
    with TestClient(app) as client:
        account(client,'no_photo_seller')
        r=post(client,'/listings/save',dict(template='sale',title='Товар без фотографии',description='Полное описание товара без фотографии.',amountRub='500',city='Екатеринбург',status='published',photos=[]))
        assert r.status_code==200,r.text
        assert r.json()['data']['photos']==[] and r.json()['data']['status']=='published'
        assert client.get('/api/v1/marketplace/state').json()['data']['listings'][0]['photos']==[]

def test_first_contract_recovers_realistic_phone_negotiation(database_url,tmp_path,monkeypatch):
    from backend.chat_extraction_adapter import BackendChatExtractor
    monkeypatch.setenv('MARKETPLACE_UPLOAD_DIR',str(tmp_path/'uploads'))
    app=create_app(database_url)
    class Refused:
        async def complete(self,**kwargs):return 'Разговоры на чувствительные темы могут быть ограничены.'
    app.state.chat_extractor=BackendChatExtractor(Refused())
    with TestClient(app) as seller,TestClient(app) as buyer:
        account(seller,'recovery_seller');account(buyer,'recovery_buyer')
        listing=post(seller,'/listings/save',dict(template='sale',title='Телефон Android',description='Бомбезный телефон, летает просто, комплект полный.',amountRub='27650',city='Екатеринбург',status='published',photos=[])).json()['data']
        cid=post(buyer,f"/listings/{listing['id']}/conversation",{}).json()['data']['id']
        for i,(client,text) in enumerate([(buyer,'здаров хотел бы купить его за 5к'),(seller,'не брат дешевле 10 не хотел бы'),(buyer,'ну давай за 7'),(seller,'хорошо согласен')]):
            assert post(client,f'/conversations/{cid}/messages',{'client_message_id':str(i),'text':text}).status_code==200
        r=post(buyer,f'/conversations/{cid}/draft',{});assert r.status_code==200,r.text
        did=r.json()['data']['deal_id']
        d=buyer.get('/api/v1/deals/'+did).json()['data']
        assert d['terms']['amount_minor']==700000
        assert not d['conflicting_fields']
        assert not d['ready_for_generation']
        assert d['extraction_candidates']['extraction_method']=='explicit_facts'
        assert 'часть условий' in d['messages'][0]['content']
        assert 'Провайдер AI' not in d['messages'][0]['content']
        assert post(buyer,f'/conversations/{cid}/draft',{}).json()['data']['deal_id']==did
