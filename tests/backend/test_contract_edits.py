from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient
from test_api import api,prepared,post,login,ORIGIN

def current(client,id):return client.get('/api/v1/deals/'+id).json()['data']
def edit(client,id,**changes):
 d=current(client,id)
 return post(client,f'/deals/{id}/terms',dict(expected_version=d['version'],expected_updated_at=d['updated_at'],timezone=d['timezone'],**changes))

def test_manual_edit_invalidates_signatures_and_verification(api):
 id,sig=prepared(api)
 post(api,f'/deals/{id}/send',sig)
 old=current(api,id)
 response=edit(api,id,terms={'amount_minor':700000})
 assert response.status_code==200,response.text
 d=current(api,id)
 assert d['version']==2 and d['terms']['amount_minor']==700000
 assert d['approvals']==[] and d['verification'] is None and d['contract'] is None and d['sent_at'] is None
 assert d['field_provenance']['amount_minor']['origin']=='manual'
 assert post(api,f'/deals/{id}/send',sig).status_code==409
 stale=post(api,f'/deals/{id}/terms',dict(expected_version=2,expected_updated_at=old['updated_at'],timezone=d['timezone'],terms={'amount_minor':800000}))
 assert stale.status_code==409

def test_manual_rental_local_dates_roundtrip_and_schedule(api):
 id,_=prepared(api,'rental')
 r=edit(api,id,terms={},local_dates={'starts_at':'2028-02-01T00:00:00','handover_deadline_at':'2028-02-02T18:00:00'},rental_last_day='2028-07-31',property_address='Екатеринбург, Ленина 1',**{})
 # default UTC works; now explicitly switch zone using the same wall times
 assert r.status_code==200,r.text
 d=current(api,id)
 r=post(api,f'/deals/{id}/terms',dict(expected_version=d['version'],expected_updated_at=d['updated_at'],timezone='Asia/Yekaterinburg',terms={},local_dates={'starts_at':'2028-02-01T00:00:00','handover_deadline_at':'2028-02-02T18:00:00'},rental_last_day='2028-07-31'))
 assert r.status_code==200,r.text
 d=current(api,id)
 assert d['terms']['starts_at']=='2028-01-31T19:00:00Z'
 assert d['terms']['ends_at_exclusive']=='2028-07-31T19:00:00Z'
 bad=edit(api,id,local_dates={'starts_at':'2028-02-30T00:00:00'})
 assert bad.status_code!=200
 assert current(api,id)['terms']==d['terms']

def test_clear_only_deadline_keeps_other_terms(api):
 id,_=prepared(api)
 before=current(api,id)['terms']
 r=edit(api,id,local_dates={'confirmation_deadline_at':None})
 assert r.status_code==200,r.text
 d=current(api,id)
 assert d['terms']=={k:v for k,v in before.items() if k!='confirmation_deadline_at'}
 assert not d['ready_for_generation']


def test_withdraw_before_second_signature_prevents_reserve(api):
 id,sig=prepared(api);post(api,f'/deals/{id}/send',sig)
 r=post(api,f'/deals/{id}/withdraw',{'expected_version':1},key='withdraw')
 assert r.status_code==200,r.text
 assert post(api,f'/deals/{id}/withdraw',{'expected_version':1},key='withdraw').json()['data']==r.json()['data']
 login(api,'buyer');post(api,'/wallet/topups',{'amount_minor':10000000})
 assert post(api,f'/deals/{id}/accept',sig).status_code==409
 assert api.get('/api/v1/me/finance').json()['data']['reserved_minor']==0
 assert not current(api,id).get('simulation_id')


def test_recipient_declines_and_cannot_edit_owner_terms(api):
 id,sig=prepared(api);post(api,f'/deals/{id}/send',sig);login(api,'buyer')
 d=current(api,id)
 assert d['messages']==[] and d['field_provenance']=={} and d['description']==''
 assert edit(api,id,terms={'amount_minor':700000}).status_code==403
 assert post(api,f'/deals/{id}/withdraw',{'expected_version':1}).status_code==403
 declined=post(api,f'/deals/{id}/decline',{'expected_version':1})
 assert declined.status_code==200
 assert declined.json()['data']['messages']==[] and declined.json()['data']['field_provenance']=={}
 assert post(api,f'/deals/{id}/accept',sig).status_code==409


def test_withdraw_racing_second_signature_has_one_winner(api):
 id,sig=prepared(api);post(api,f'/deals/{id}/send',sig)
 sender=TestClient(api.app,headers=ORIGIN);login(sender,'seller')
 login(api,'buyer');post(api,'/wallet/topups',{'amount_minor':10000000})
 receiver=TestClient(api.app,headers=ORIGIN);login(receiver,'buyer')
 from threading import Barrier
 barrier=Barrier(2)
 def action(which):
  barrier.wait()
  return post(sender if which=='withdraw' else receiver,f'/deals/{id}/{which}',{'expected_version':1} if which=='withdraw' else sig)
 with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(action,['withdraw','accept']))
 assert sorted(r.status_code for r in results)==[200,409],[r.text for r in results]
 d=current(api,id);finance=api.get('/api/v1/me/finance').json()['data']
 if d.get('offer_closed'):
  assert not d.get('simulation_id') and finance['reserved_minor']==0
 else:
  assert d['simulation_id'] and len(d['approvals'])==2 and finance['reserved_minor']>0
  login(api,'seller')
  assert post(api,f'/deals/{id}/withdraw',{'expected_version':1}).status_code==409
 sender.close();receiver.close()


def test_edited_rental_can_be_signed_and_executed_with_exact_timezone(api):
 id,_=prepared(api,'rental');d=current(api,id)
 body=dict(expected_version=d['version'],expected_updated_at=d['updated_at'],timezone='Asia/Yekaterinburg',terms={},local_dates={'starts_at':'2028-02-01T00:00:00','handover_deadline_at':'2028-02-02T18:00:00'},rental_last_day='2028-07-31',property_address='Екатеринбург, Ленина 1')
 r=post(api,f'/deals/{id}/terms',body);assert r.status_code==200,r.text
 d=current(api,id)
 r=post(api,f'/deals/{id}/prepare',dict(recipient_login='buyer',expected_version=d['version'],initial_time='2026-12-01T00:00:00Z',confirmed_amounts={k:v for k,v in d['terms'].items() if k.endswith('_minor')},accept_escrow=True,property_address=d['property_address']))
 assert r.status_code==200,r.text
 d=current(api,id);sig=dict(expected_version=d['version'],dsl_sha256=d['verification']['dsl_sha256'])
 assert d['contract']['execution_context']['timezone']=='Asia/Yekaterinburg'
 assert d['contract']['dsl']['terms']['starts_at']=='2028-01-31T19:00:00Z'
 assert post(api,f'/deals/{id}/send',sig).status_code==200
 login(api,'buyer');post(api,'/wallet/topups',dict(amount_minor=10000000))
 r=post(api,f'/deals/{id}/accept',sig,key='accept-private');assert r.status_code==200,r.text
 assert r.json()['data']['messages']==[] and r.json()['data']['field_provenance']=={}
 repeated=post(api,f'/deals/{id}/accept',sig,key='accept-private')
 assert repeated.json()['data']['messages']==[] and repeated.json()['data']['description']==''
 d=current(api,id)
 run=api.get('/api/v1/simulations/'+d['simulation_id']).json()['data']
 with api.app.state.store.transaction() as db:stored=api.app.state.store.get(db,'run:'+d['simulation_id'])
 assert stored['contract']['dsl']['terms']['starts_at']=='2028-01-31T19:00:00Z'
 assert stored['contract']['execution_context']['timezone']=='Asia/Yekaterinburg'
 assert post(api,f'/deals/{id}/decline',dict(expected_version=d['version'])).status_code==409
