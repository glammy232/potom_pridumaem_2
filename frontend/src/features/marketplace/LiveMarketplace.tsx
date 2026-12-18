import {useEffect,useRef,useState} from 'react';
import {request} from '../../api/http';
import {Button,Notice} from '../../components/ui';
import {Marketplace} from './Marketplace';
import type {Listing,MarketplaceState} from './types';
import './alternative.css';
import './live.css';

export default function LiveMarketplace({route,navigate}:{route:string;navigate:(path:string)=>void}) {
  const [state,setState]=useState<MarketplaceState|null>(null);
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  const [busyMessage,setBusyMessage]=useState('Сохраняем изменения…');
  const current=useRef<MarketplaceState|null>(null);
  const saving=useRef(false);
  const active=useRef(true);
  const [loadError,setLoadError]=useState('');
  const flight=useRef<{controller:AbortController;promise:Promise<void>}|null>(null);
  const load=():Promise<void>=>{
    if(flight.current)return flight.current.promise;
    const task={controller:new AbortController(),promise:Promise.resolve()};
    let timedOut=false;
    const timeout=setTimeout(()=>{timedOut=true;task.controller.abort();},15000);
    task.promise=(async()=>{try{
      const value=await request('/marketplace/state',undefined,task.controller.signal);
      if(active.current&&!task.controller.signal.aborted){current.current=value;setState(value);setLoadError('');}
    }catch(e){
      if(!active.current||task.controller.signal.aborted&&!timedOut)return;
      const message=timedOut?'Не удалось загрузить объявления и чаты. Повторите загрузку.':(e as Error).message;
      setLoadError(message);throw Error(message);
    }finally{clearTimeout(timeout);if(flight.current===task)flight.current=null;}})();
    flight.current=task;return task.promise;
  };
  useEffect(()=>{active.current=true;void load().catch(()=>{});const timer=setInterval(()=>{if(!saving.current)void load().catch(()=>{});},4000);return()=>{active.current=false;flight.current?.controller.abort();flight.current=null;clearInterval(timer);};},[]);
  const run=async<T,>(fn:()=>Promise<T>,message='Сохраняем изменения…'):Promise<T>=>{if(saving.current)throw Error('Дождитесь сохранения');saving.current=true;setBusyMessage(message);setBusy(true);setError('');try{return await fn();}catch(e){setError((e as Error).message);throw e;}finally{saving.current=false;setBusy(false);}};
  const saveListing=async(listing:Listing)=>run(async()=>{
    const existing=current.current?.listings.find(x=>x.id===listing.id);
    const result=await request('/listings/save',{
      ...(existing?{id:listing.id,revision:(existing as Listing&{revision:number}).revision}:{}),
      template:listing.template,title:listing.title,description:listing.description,amountRub:listing.amountRub,
      priceFrom:listing.priceFrom,city:listing.city,location:listing.location,serviceMode:listing.serviceMode,
      status:listing.status,photos:listing.photos.map(p=>({data:p.src,name:p.name})),
    });await load();return result as Listing;
  });
  const update=(next:MarketplaceState)=>{
    const previous=current.current;if(!previous)return;
    if(next.user.fullName!==previous.user.fullName){void run(async()=>{await request('/me/profile',{full_name:next.user.fullName});await load();}).catch(()=>{});return;}
    for(const c of next.conversations){const old=previous.conversations.find(x=>x.id===c.id);if(!old)continue;
      if(c.messages.length>old.messages.length){const message=c.messages.at(-1)!;void run(async()=>{await request(`/conversations/${c.id}/messages`,{client_message_id:message.id,text:message.text});await load();}).catch(()=>{});return;}
      if(c.unread===0&&old.unread>0){const seq=(old as typeof old&{lastSeq:number}).lastSeq;void request(`/conversations/${c.id}/read`,{seq}).then(load).catch(e=>setError(e.message));return;}
    }
  };
  if(!state)return <div className="loading-state">{error||loadError?<><p>{error||loadError}</p><Button onClick={()=>void load().catch(()=>{})}>Повторить</Button></>:'Загружаем объявления…'}</div>;
  return <div className="mp-alternative mp-live">
    {(error||loadError)&&<Notice tone="danger">{error||loadError}</Notice>}
    {busy&&<div className="mp-live-progress" role="status">{busyMessage}</div>}
    <Marketplace state={state} route={route} navigate={navigate} onChange={update} onCreateDraft={()=>{}}
      live={{saveListing,deleteListing:async id=>run(async()=>{await request(`/listings/${id}/delete`,{});await load();}),hideConversation:async (id,scope="self")=>run(async()=>{await request(`/conversations/${id}/hide`,{scope});await load();navigate('/chats');}),contact:async listing=>run(async()=>{const c=await request(`/listings/${listing.id}/conversation`,{});await load();return c.id;}),
        begin:async id=>{try{await run(async()=>{const result=await request(`/conversations/${id}/draft`,{refresh:false});navigate(`/deal/${result.deal_id}/interview`);},'Агент разбирает объявление и переписку…');}catch{}},
        openContract:description=>{const id=description.match(/№([^ ·]+)/)?.[1];if(id)navigate(`/deal/${id}/contract`);}
      }}/>
  </div>;
}
