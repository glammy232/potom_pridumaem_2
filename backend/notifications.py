"""Per-user notification feed derived from authoritative contracts and ledger."""
from datetime import datetime, timezone
from sqlalchemy import select
from fastapi import Request
from pydantic import BaseModel, Field
from .storage import Ledger

def register_notifications(app, store, service, session_user, data):
    def feed(db, user):
        rows=[]
        def add(key,title,text,path,stamp):
            rows.append(dict(id=key,title=title,text=text,path=path,date=stamp,read=bool(store.get(db,'notice-read:'+user+':'+key))))
        for d in store.all(db,'deal'):
            if d.get('deleted_at') or user not in (d.get('creator_id'), d.get('recipient_id')):continue
            if d.get('sent_at') and d.get('recipient_id')==user:
                add('offer:'+d['deal_id']+':'+str(d['version']),'Предложен договор',d['title'],'/deal/'+d['deal_id']+'/party',d['sent_at'])
        finance=service.finance(db,user)
        now=datetime.fromisoformat(finance['as_of'].replace('Z','+00:00'))
        for e in finance['events']:
            due=datetime.fromisoformat(e['due_at'].replace('Z','+00:00'))
            days=(due-now).total_seconds()/86400
            if days>14 or e.get('blocked'):continue
            bucket='overdue' if days<0 else '1' if days<=1 else '3' if days<=3 else '14'
            if e['conditional']:
                title='Требуется подтверждение' if days>=0 else 'Срок подтверждения прошёл'
            else:title='Предстоящая оплата' if days>=0 else 'Срок оплаты прошёл'
            add('due:'+e['id']+':'+e['due_at']+':'+bucket,title,e['title']+' · '+due.strftime('%d.%m.%Y %H:%M UTC'),'/deal/'+e['deal_id']+'/contract',finance['as_of'])
        for r in db.scalars(select(Ledger).where(Ledger.user_id==user,Ledger.available_delta>0).order_by(Ledger.created_at.desc()).limit(50)):
            if not r.deal_id:continue
            d=store.get(db,'deal:'+r.deal_id) or {}
            add('ledger:'+r.id,'Поступление на кошелёк',str(r.available_delta/100)+' ₽ · '+d.get('title','Договор'),'/deal/'+r.deal_id+'/contract',r.virtual_time)
        return sorted(rows,key=lambda r:r['date'],reverse=True)[:100]
    @app.get('/api/v1/me/notifications')
    def notifications(request:Request):
        with store.transaction() as db:
            user=session_user(db,request).id
            items=feed(db,user)
            return data(request,dict(items=items,unread=sum(not r['read'] for r in items)))
    class Read(BaseModel):
        ids:list[str]=Field(max_length=100)
    @app.post('/api/v1/me/notifications/read')
    def read_notifications(body:Read,request:Request):
        with store.transaction() as db:
            user=session_user(db,request).id
            allowed={r['id'] for r in feed(db,user)}
            for key in set(body.ids)&allowed:store.put(db,'notice-read:'+user+':'+key,'notification_read',{'read':True})
            return data(request,{'ok':True})
