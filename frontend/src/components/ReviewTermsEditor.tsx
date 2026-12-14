import {useEffect,useState} from 'react';
import type {Deal} from '../api/types';
import {fieldLabels,parseRubles,templateFields} from '../api/interview';
import {Button,Notice} from './ui';
import {FieldSource} from './FieldSource';
export function calendarInput(value:string,zone:string,dateOnly=false){
 if(!value)return '';
 const p=Object.fromEntries(new Intl.DateTimeFormat('en-GB',{timeZone:zone,year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'}).formatToParts(new Date(value)).map(p=>[p.type,p.value]));
 return `${p.year}-${p.month}-${p.day}`+(dateOnly?'':`T${p.hour}:${p.minute}:${p.second}`);
}
export function ReviewTermsEditor({deal,onSave,onDirty}:{deal:Deal;onSave:(body:any)=>Promise<boolean>;onDirty:(value:boolean)=>void}){
 const zone=deal.server?.timezone||'UTC';
 const initial=()=>Object.fromEntries([...templateFields[deal.template],...(deal.template==='rental'?['property_address']:[])].map(k=>{const v=k==='property_address'?deal.server?.property_address:deal.server?.terms?.[k];return [k,v==null?'':k.endsWith('_minor')?String(v/100):k==='ends_at_exclusive'?calendarInput(new Date(new Date(v).getTime()-1).toISOString(),zone,true):k.endsWith('_at')?calendarInput(v,zone):Array.isArray(v)?v.join('\n'):String(v)];}));
 const [values,setValues]=useState<Record<string,string>>(initial),[timezone,setTimezone]=useState(zone),[dirty,setDirty]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState('');
 useEffect(()=>{setValues(initial());setTimezone(zone);setDirty(false);onDirty(false);},[deal.version,deal.server?.updated_at]);
 const change=(key:string,value:string)=>{setValues(v=>({...v,[key]:value}));setDirty(true);onDirty(true);setError('');};
 const save=async()=>{setBusy(true);setError('');try{
  const terms:Record<string,any>={},local_dates:Record<string,any>={};
  for(const key of templateFields[deal.template]){
   const v=values[key]?.trim()||'';
   if(key==='ends_at_exclusive')continue;
   if(key.endsWith('_at'))local_dates[key]=v||null;
   else if(!v)terms[key]=null;
   else if(key.endsWith('_minor')){const minor=parseRubles(v);if(minor===null||minor<(key==='deposit_minor'?0:1))throw Error(`Проверьте поле «${fieldLabels[key]}»`);terms[key]=minor;}
   else if(key==='payment_day')terms[key]=Number(v);
   else if(key==='acceptance_criteria')terms[key]=v.split('\n').map(s=>s.trim()).filter(Boolean);
   else terms[key]=v;
  }
  const ok=await onSave({expected_version:deal.version,expected_updated_at:deal.server?.updated_at||deal.updated_at,terms,local_dates,timezone,...(deal.template==='rental'?{rental_last_day:values.ends_at_exclusive,property_address:values.property_address}:{})});
  if(ok){setDirty(false);onDirty(false);}else setError('Не удалось сохранить. Проверьте сообщение сервера и повторите.');
 }catch(e){setError((e as Error).message);}finally{setBusy(false);}};
 return <form className="review-editor" onSubmit={e=>{e.preventDefault();void save();}}>
 <label className="answer-field">Часовой пояс сделки<input disabled={busy} list="deal-zones" value={timezone} onChange={e=>{setTimezone(e.target.value);setDirty(true);onDirty(true);}}/><datalist id="deal-zones">{['UTC','Europe/Moscow','Asia/Yekaterinburg','Asia/Novosibirsk','Asia/Vladivostok'].map(z=><option key={z} value={z}/>)}</datalist></label>
 {Object.keys(values).map(key=><label className="answer-field" key={key}><span>{key==='ends_at_exclusive'?'Последний день аренды (включительно)':fieldLabels[key]}{key.endsWith('_minor')?' · ₽':''}{key.endsWith('_at')||key==='ends_at_exclusive'?` · ${timezone}`:''}</span>
 {key==='acceptance_criteria'?<textarea disabled={busy} aria-label={fieldLabels[key]} value={values[key]} onChange={e=>change(key,e.target.value)} rows={3}/>:key==='late_policy_preset'?<select disabled={busy} aria-label={fieldLabels[key]} value={values[key]} onChange={e=>change(key,e.target.value)}><option value="">Не согласовано</option><option value="none">Без пени</option><option value="standard">Стандартные правила</option></select>:<input disabled={busy} aria-label={fieldLabels[key]} type={key==='ends_at_exclusive'?'date':key.endsWith('_at')?'datetime-local':key==='payment_day'?'number':'text'} step={key.endsWith('_at')?1:undefined} value={values[key]} onChange={e=>change(key,e.target.value)}/>}
 <FieldSource deal={deal} field={key}/></label>)}
 {error&&<Notice tone="danger">{error}</Notice>}{dirty&&<p role="status">Сохраните правки и подтвердите новую версию. Прежнее согласие и подписи сбросятся.</p>}<Button type="submit" busy={busy} disabled={!dirty}>Сохранить условия</Button>
 </form>;
}
