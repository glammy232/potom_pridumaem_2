import {ReviewTermsEditor} from '../components/ReviewTermsEditor';
import {FieldSource} from '../components/FieldSource';
import { useEffect, useRef, useState } from 'react';
import { Bot, Check, CheckCircle2, ChevronRight, Info, Send, ShieldCheck, Sparkles, UserRound } from 'lucide-react';
import type { Deal } from '../api/types';
import { request } from '../api/http';
import { displayTerm, fieldLabels, interviewState } from '../api/interview';
import { DealPaymentFlow } from '../components/DealPaymentFlow';
import { templateNames } from '../data/fixtures';
import { Button, Dialog, Notice, PageHeading } from '../components/ui';

export function Interview({aiLive=false,deal,onSend,onGenerate,onBack,onSaveTerms,busy,error,virtualTime}:{virtualTime?:string;aiLive?:boolean;deal:Deal;onSend:(text:string)=>Promise<boolean>;onAnswers:(answers:{index:number;text:string}[])=>Promise<boolean>;onGenerate:(recipient:string,confirmation:{amounts:Record<string,number>;accept_escrow:boolean;property_address?:string})=>void;onBack:()=>void;onSaveTerms?:(body:any)=>Promise<boolean>;busy:boolean;error?:string}) {
 const address=deal.server?.property_address || '';
 const state=interviewState(deal.template,deal.server);
 const draftKey='interview-reply:'+deal.deal_id;
 const [pending,setPending]=useState<{text:string;after:number}|null>(null);
 const sending=useRef(false);
 const [reply,setReply]=useState(()=>{const saved=sessionStorage.getItem(draftKey)||'';const last=deal.messages.filter(m=>m.role==='user').at(-1)?.content;if(saved&&saved===last){sessionStorage.removeItem(draftKey);return '';}return saved;});
 useEffect(()=>{const last=deal.messages.filter(m=>m.role==='user').at(-1)?.content;if(reply&&reply===last){setReply('');sessionStorage.removeItem(draftKey);}},[deal.messages]);
 const openReview=()=>{setAgreed(false);setReview(true);};
 const [reviewDirty,setReviewDirty]=useState(false);
 useEffect(()=>{setAgreed(false);setDialog(false);},[deal.version,deal.server?.draft_revision]);
 const [review,setReview]=useState(()=>window.location.hash.endsWith('/review')),[agreed,setAgreed]=useState(false);
 useEffect(()=>{if(review)window.scrollTo({top:0,behavior:'instant'});},[review]);
 const parsedAmounts=Object.fromEntries(state.fields.filter(key=>key.endsWith('_minor')).map(key=>[key,state.terms[key]]));
 const addressValid=deal.template!=='rental'||address.trim().length>=5;
 const moneyValid=addressValid&&Object.entries(parsedAmounts).every(([key,value])=>Number.isSafeInteger(value)&&value>=(key==='deposit_minor'?0:1)&&value<=1_000_000_000);
 const [recipient,setRecipient]=useState(deal.recipient_login||''),[dialog,setDialog]=useState(false);
 const [recipientChecked,setRecipientChecked]=useState(false);
 const [lookup,setLookup]=useState<{login:string;valid:boolean;message:string}|null>(null);
 const first=useRef(false),box=useRef<HTMLDivElement>(null),input=useRef<HTMLTextAreaElement>(null);
 useEffect(()=>{if(aiLive&&!busy&&!deal.messages.length&&!first.current){first.current=true;onSend(deal.description);}},[aiLive,busy,deal.deal_id]);
 useEffect(()=>{box.current?.scrollTo({top:box.current.scrollHeight,behavior:'smooth'});},[deal.messages.length,busy,pending]);
 useEffect(()=>{if(!dialog)return;setLookup(null);const normalized=recipient.trim().replace(/^@/,'').toLowerCase();if(!/^[a-z][a-z0-9_]{2,31}$/.test(normalized))return;
  let cancelled=false;const timer=setTimeout(async()=>{try{const user=await request('/users/lookup?login='+encodeURIComponent(normalized));if(!cancelled)setLookup({login:user.login,valid:true,message:'Логин найден'});}catch(e){if(!cancelled)setLookup({login:normalized,valid:false,message:(e as Error).message});}},350);
  return ()=>{cancelled=true;clearTimeout(timer);};
 },[recipient,dialog]);
 const recipientFormatValid=/^[a-z][a-z0-9_]{2,31}$/.test(recipient.trim().replace(/^@/,'').toLowerCase());
 const change=(value:string)=>{setReply(value);sessionStorage.setItem(draftKey,value);};
 const submit=async()=>{
  if(!reply.trim()||busy||sending.current)return;
  const text=reply; sending.current=true;
  setPending({text,after:deal.messages.length});change('');
  try {if(await onSend(text)){sessionStorage.removeItem(draftKey);}else{change(text);}}
  catch {change(text);}
  finally {setPending(null);sending.current=false;input.current?.focus();}
 };
 const savedMessages=deal.messages.length?deal.messages:[{role:'user',content:deal.description}];
 const messages=pending&&!deal.messages.slice(pending.after).some(m=>m.role==='user'&&m.content===pending.text)?[...savedMessages,{role:'user',content:pending.text}]:savedMessages;
 const recipientDialog = <Dialog open={dialog} onClose={()=>{if(!busy)setDialog(false);}} title="Кому отправить договор?">{error&&<Notice tone="danger">{error}</Notice>}<form className="account-form" onSubmit={e=>{e.preventDefault();if(lookup?.valid&&moneyValid&&agreed&&!busy)onGenerate(lookup.login,{amounts:parsedAmounts,accept_escrow:true,...(deal.template==='rental'?{property_address:address.trim()}:{})});}}><label className="answer-field"><span>Логин получателя</span><input readOnly={!!deal.server?.marketplace_counterparty_id} autoFocus required autoComplete="off" value={recipient} onBlur={()=>setRecipientChecked(true)} aria-invalid={recipientChecked&&!!recipient.trim()&&!recipientFormatValid} onChange={e=>{setRecipient(e.target.value);setLookup(null);}} placeholder="Например, egor" aria-describedby="recipient-hint recipient-status"/></label><p id="recipient-hint" className="action-hint">{deal.server?.marketplace_counterparty_id?'Получатель выбран из исходной переписки.':'Попросите вторую сторону назвать логин из её профиля.'}</p><p id="recipient-status" className={`recipient-status ${lookup?.valid?'found':''}`} role="status">{!recipient.trim()?'':!recipientFormatValid?(recipientChecked?'Проверьте логин получателя.':''):lookup?(lookup.valid?`Найден @${lookup.login}`:lookup.message):'Проверяем логин…'}</p><div className="dialog-actions"><Button variant="secondary" disabled={busy} onClick={()=>setDialog(false)}>Назад</Button><Button type="submit" busy={busy} disabled={!lookup?.valid||!moneyValid||!agreed}>Подготовить договор</Button></div>{busy&&<p className="muted" role="status">Готовим договор к подписи. Это может занять до минуты.</p>}</form></Dialog>;
 if(review)return <>{deal.server?.marketplace_conversation_id&&<a className="text-button" href={`#/chats/${deal.server.marketplace_conversation_id}`}>К переписке</a>}<PageHeading title="Проверьте условия договора" subtitle={deal.title || templateNames[deal.template]}/><section className="panel conditions-review"><div className="conditions-review-grid"><section className="conditions-review-terms"><h2>Ваша договорённость</h2>{onSaveTerms?<ReviewTermsEditor deal={deal} onSave={onSaveTerms} onDirty={value=>{setReviewDirty(value);if(value)setAgreed(false);}}/>:<dl className="review-terms">{state.fields.map(key=><div key={key}><dt>{fieldLabels[key]}</dt><dd>{displayTerm(key,state.terms[key],deal.server?.timezone||'UTC')}</dd></div>)}</dl>}{!deal.contract&&<Button variant="ghost" disabled={busy} onClick={()=>setReview(false)}>К AI-интервью</Button>}</section><section className="conditions-review-flow"><DealPaymentFlow deal={deal}/></section></div><footer className={`conditions-review-actions ${agreed?'is-confirmed':'needs-consent'}`}><label className={`review-consent ${agreed?'is-checked':''}`}><input type="checkbox" checked={agreed} disabled={busy||reviewDirty||!state.ready} onChange={e=>setAgreed(e.target.checked)}/><span><strong>Условия и суммы верны</strong></span></label><small>Согласие относится к версии {deal.version}</small><Button disabled={!agreed||!moneyValid||busy||reviewDirty||!state.ready} onClick={()=>setDialog(true)}>{deal.server?.marketplace_counterparty_id?'Подготовить договор':'Выбрать получателя'}<ChevronRight size={17}/></Button></footer></section>{recipientDialog}</>;

 return <>{deal.server?.marketplace_conversation_id&&<a className="text-button" href={`#/chats/${deal.server.marketplace_conversation_id}`}>К переписке</a>}<PageHeading eyebrow={templateNames[deal.template].toUpperCase()} title="Уточним условия сделки"/>
 {(virtualTime || deal.server?.execution_context?.virtual_time)&&<p className="muted">Время эмулятора: {new Date(virtualTime || deal.server?.execution_context?.virtual_time || '').toLocaleString('ru-RU',{timeZone:deal.server?.timezone||'UTC'})} ({deal.server?.timezone||'UTC'}). Сроки договора проверяются по этим часам.</p>}
 <div className="interview-workspace">
  <section className="panel interview-chat" aria-label="Интервью по сделке">
   <header className="interview-chat-head"><span className="interview-agent-icon"><Sparkles size={22}/></span><div><h2>Помощник по сделке</h2>{busy&&<p role="status">Готовим ответ…</p>}</div><span className="interview-live"><i/>{aiLive?'AI-агент':'Демо'}</span></header>
   <div ref={box} className="interview-thread" role="log" aria-live="polite" aria-relevant="additions">
    {messages.map((m,i)=>{const last=i===messages.length-1&&m.role==='assistant';return <div className={`interview-message ${m.role}`} key={i}><span className="interview-message-icon">{m.role==='assistant'?<Bot size={18}/>:<UserRound size={17}/>}</span><div><small>{m.role==='assistant'?'Помощник':'Вы'}</small><div className="interview-bubble">{last?(state.ready?'Условия собраны.':m.content):m.content}</div></div></div>;})}
    {(busy||pending)&&<div className="interview-message assistant"><span className="interview-message-icon"><Bot size={18}/></span><div className="interview-bubble interview-thinking"><i/><i/><i/><span>Помощник готовит ответ</span></div></div>}
    {!busy&&!!deal.server?.interview_recovery&&<Button variant="secondary" onClick={()=>onSend(deal.messages.filter(m=>m.role==='user').at(-1)?.content||deal.description)}>Повторить отправку</Button>}
    {!busy&&!deal.messages.length&&<div className="interview-start"><Sparkles size={22}/><Button variant="secondary" onClick={()=>onSend(aiLive?deal.description:'пример')}>{aiLive?'Начать уточнение':'Загрузить пример'}</Button></div>}
   </div>
   <form className="interview-composer" onSubmit={e=>{e.preventDefault();submit();}}>
    <label htmlFor="interview-answer">{state.ready?'Хотите что-то изменить?':'Ваш ответ'}</label>
    <div className="interview-compose-box"><textarea id="interview-answer" ref={input} value={reply} onChange={e=>change(e.target.value)} maxLength={8000} rows={2} disabled={busy||!!pending} placeholder={state.ready?'Например: измени сумму на 30 000 рублей':'Напишите своими словами…'} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();submit();}}}/><Button type="submit" busy={busy} disabled={!reply.trim()} aria-label="Отправить ответ"><Send size={18}/>Отправить</Button></div>
    
   </form>
   {state.ready&&<div className="interview-continue"><Button className="full-width" disabled={busy||!!reply.trim()} onClick={openReview}>Проверить условия<ChevronRight size={17}/></Button>{!!reply.trim()&&<p className="action-hint">Сначала отправьте или удалите набранный ответ.</p>}</div>}
  </section>
  <aside className="interview-summary">
   <section className="panel interview-summary-card"><div className="interview-summary-top"><span>Условия</span><span>{state.complete} / {state.fields.length}</span></div><div className="interview-progress" role="progressbar" aria-label="Полнота условий" aria-valuemin={0} aria-valuemax={state.fields.length} aria-valuenow={state.complete}><span style={{width:`${state.complete/state.fields.length*100}%`}}/></div>
    <>{deal.template==='rental'&&deal.server?.rental_duration_months&&<div className="interview-summary-note"><Info size={18}/><p>Срок аренды: {deal.server.rental_duration_months} мес.</p></div>}</><ol className="interview-conditions">{state.fields.map(key=>{const conflict=state.conflicts.some(c=>c.path==='/terms/'+key),done=Object.hasOwn(state.terms,key)&&!conflict;return <li key={key} className={done?'done':key===state.next?'current':''}><span className="interview-condition-icon">{done?<Check size={13}/>:conflict?<Info size={13}/>:<span/>}</span><div><span>{fieldLabels[key]}</span><strong>{conflict?'Нужно согласовать':displayTerm(key,state.terms[key],deal.server?.timezone||'UTC')}</strong><FieldSource deal={deal} field={key}/></div></li>;})}</ol>
    {!state.ready&&<div className="interview-next"><Info size={18}/><p>Нужно уточнить: {fieldLabels[state.next]?.toLowerCase()||'условия'}</p></div>}

   </section>

  </aside>
 </div><Button variant="ghost" onClick={onBack} disabled={busy}>К моим сделкам</Button>
 {recipientDialog}
 </>;
}
