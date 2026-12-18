import {readReducedMotion,saveReducedMotion} from '../motion';
import { useState, useEffect } from 'react';
import type { Deal, Template, Scenario, Snapshot } from '../api/types';
import { auth, request } from '../api/http';
import { parseRubles } from '../api/money';
import { Button, Dialog, Notice, PageHeading, fullDate, money } from '../components/ui';
import { PasswordInput } from '../components/PasswordInput';
import { signatureDate, partyRole } from '../components/ContractDocument';
import { SigningIdentity, useSigningName } from '../components/SigningIdentity';
import { Rules } from './Contract';
import { LogOut, Moon, Sun, Monitor, UserRound, KeyRound, AtSign, Wallet } from 'lucide-react';
import type { Theme } from '../session';
export function AuthScreen({onLogin,onBack,initialRegister=false}:{onLogin:(login:string,registered:boolean)=>void;onBack?:()=>void;initialRegister?:boolean}) {
 const [login,setLogin]=useState(''),[password,setPassword]=useState(''),[register,setRegister]=useState(initialRegister),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const [checked,setChecked]=useState({login:false,password:false});
 const loginError = !login.trim() ? 'Введите логин.' : !/^[A-Za-z][A-Za-z0-9_]{2,31}$/.test(login.trim()) ? '3–32 символа: латиница, цифры и _. Первый символ — буква.' : '';
 const passwordError = !password ? 'Введите пароль.' : password.length < 8 || password.length > 128 ? 'Пароль должен содержать от 8 до 128 символов.' : '';
 const switchMode=(value:boolean)=>{setRegister(value);setError('');setChecked({login:false,password:false});};
 return <div className="auth-shell"><main className="auth-content"><img className="auth-logo" src="/payscrow-logo.svg" width="64" height="64" alt="PayScrow" /><PageHeading title="Программируемые платежи" subtitle="Учебная платформа · виртуальные средства"/><section className="panel profile-panel"><h2 className="auth-form-title">{register?'Регистрация':'Вход'}</h2>{error&&<Notice tone="danger">{error}</Notice>}<form noValidate className="account-form" onSubmit={async e=>{e.preventDefault();setChecked({login:true,password:true});if(loginError||passwordError)return;setBusy(true);setError('');try{const user=await auth.login(login.trim(),password,register);setPassword('');onLogin(user.login,register);}catch(e){setError((e as Error).message);}finally{setBusy(false);}}}><label className="answer-field">Логин<input required autoComplete="username" value={login} onBlur={()=>setChecked(v=>({...v,login:true}))} aria-invalid={checked.login&&!!loginError} aria-describedby={checked.login&&loginError?'auth-login-error':undefined} onChange={e=>setLogin(e.target.value)}/>{checked.login&&loginError&&<small className="field-error" id="auth-login-error" role="alert">{loginError}</small>}</label><label className="answer-field">Пароль<PasswordInput required autoComplete={register?'new-password':'current-password'} value={password} onBlur={()=>setChecked(v=>({...v,password:true}))} aria-invalid={checked.password&&!!passwordError} aria-describedby={checked.password&&passwordError?'auth-password-error':undefined} onChange={e=>setPassword(e.target.value)}/>{checked.password&&passwordError&&<small className="field-error" id="auth-password-error" role="alert">{passwordError}</small>}</label><Button type="submit" busy={busy}>{register?'Создать аккаунт':'Войти'}</Button><button type="button" className="text-button auth-mode-switch" onClick={()=>switchMode(!register)}>{register?'Уже есть аккаунт? Войти':'Зарегистрироваться?'}</button></form>{onBack&&<a href="#/" className="ps-auth-back" onClick={event=>{event.preventDefault();onBack();}}>На главную</a>}</section></main></div>;
}
export function Profile({initialTab='account',login,onLogin,onLogout,theme,onTheme,onContinue}:{initialTab?:string;onContinue:()=>void;login:string;onLogin:(login:string)=>void;onLogout:()=>void;theme:Theme;onTheme:(t:Theme)=>void}) {
 const [fullName,setFullName]=useState(''),[nameDraft,setNameDraft]=useState('');
 useEffect(()=>{auth.me().then(user=>setFullName(user?.full_name||'')).catch(()=>{});},[]);
 const [tab,setTab]=useState(initialTab);
 const [reducedMotion,setReducedMotion]=useState(readReducedMotion);
 useEffect(()=>setTab(initialTab),[initialTab]);
 const [dialog,setDialog]=useState<'password'|'login'|'topup'|'name'|null>(()=>window.location.hash.includes('/topup')||sessionStorage.getItem('profile-action')==='topup'?'topup':null);
 const [password,setPassword]=useState(''),[newPassword,setNewPassword]=useState(''),[username,setUsername]=useState(login),[amount,setAmount]=useState('100000');
 const [busy,setBusy]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState('');
 const close=()=>{if(busy)return;setDialog(null);setPassword('');setNewPassword('');setError('');};
 const open=(kind:'password'|'login'|'topup'|'name')=>{setDialog(kind);setNameDraft(fullName);setPassword('');setNewPassword('');setUsername(login);setError('');setMessage('');};
 const submit=async()=>{
  setBusy(true);setError('');
  try {
   if(dialog==='name') {const saved=await request('/me/profile',{full_name:nameDraft});setFullName(saved.full_name);setMessage('Фамилия и имя сохранены.');}
   if(dialog==='password') {await request('/me/password',{current_password:password,new_password:newPassword});setMessage('Пароль изменён. Другие сессии завершены.');}
   if(dialog==='login') {await request('/me/login',{login:username,password});const user=await auth.me();onLogin(user!.login);setMessage('Логин изменён.');}
   if(dialog==='topup') {const minor=parseRubles(amount);if(!minor)throw new Error('Укажите сумму от 0,01 до 10 000 000 ₽, не более двух знаков после запятой.');const result=await auth.topup(minor);setMessage(`Пополнено на ${money(minor)}. Доступно в кошельке: ${money(result.available_minor)}.`);}
   setDialog(null);setPassword('');setNewPassword('');
  } catch(e) {setError((e as Error).message);} finally {setBusy(false);}
 };
 useEffect(()=>{if(sessionStorage.getItem('profile-action')==='topup'){sessionStorage.removeItem('profile-action');open('topup');}},[]);
 return <><PageHeading title="Настройки"><Button onClick={onContinue}>{sessionStorage.getItem('profile-return')?'Вернуться к договору':'К обзору сделок'}</Button></PageHeading>
 <div className="profile-layout"><nav className="panel profile-nav" aria-label="Разделы профиля">{[['account','Аккаунт'],['appearance','Оформление']].map(([key,label])=><button key={key} className={tab===key?'selected':''} aria-current={tab===key?'page':undefined} onClick={()=>setTab(key)}>{label}</button>)}</nav>
 <section className={`panel profile-panel ${tab==='account'?'account-panel':''}`}>{tab==='account'?<><div className="account-hero"><span className="account-avatar"><UserRound size={36}/></span><h2>{fullName||login}</h2><p>@{login}</p><button className="text-button" onClick={()=>open('name')}>{fullName?'Изменить имя':'Добавить фамилию и имя'}</button></div>{message&&<Notice>{message}</Notice>}<div className="account-settings-grid">
 <button className="account-setting" onClick={()=>open('name')}><UserRound size={24}/><span><strong>Фамилия и имя</strong><small>{fullName||'Заполнить для подписи'}</small></span></button>
 <button className="account-setting" onClick={()=>open('login')}><AtSign size={24}/><span><strong>Логин</strong><small>@{login}</small></span></button>
 <button className="account-setting" onClick={()=>open('password')}><KeyRound size={24}/><span><strong>Пароль</strong><small>Изменить пароль</small></span></button>
 <button className="account-setting" onClick={()=>open('topup')}><Wallet size={24}/><span><strong>Учебный счёт</strong><small>Пополнить кошелёк</small></span></button></div>
 <div className="account-footer-actions"><Button variant="ghost" disabled={busy} onClick={async()=>{setBusy(true);try{await auth.logout();onLogout();}catch(e){setMessage((e as Error).message);}finally{setBusy(false);}}}><LogOut size={17}/>Выйти из аккаунта</Button></div>
 </>:<><h2>Оформление</h2><div className="theme-options" role="group" aria-label="Тема оформления">{([{value:'light',label:'Светлая',Icon:Sun},{value:'dark',label:'Тёмная',Icon:Moon},{value:'system',label:'Как в системе',Icon:Monitor}] as const).map(({value,label,Icon})=><button key={value} className={theme===value?'selected':''} aria-pressed={theme===value} onClick={()=>onTheme(value)}><Icon size={22}/>{label}</button>)}</div><label className="motion-setting"><span><strong>Уменьшить анимацию</strong><small>Без эффекта сворачивания окон</small></span><input type="checkbox" role="switch" checked={reducedMotion} onChange={event=>{setReducedMotion(event.target.checked);saveReducedMotion(event.target.checked);}}/></label></>}</section></div>
 <Dialog open={dialog!==null} onClose={close} title={dialog==='name'?'Фамилия и имя':dialog==='password'?'Сменить пароль':dialog==='login'?'Изменить логин':'Пополнить учебный счёт'}>{error&&<Notice tone="danger">{error}</Notice>}<form className="account-form" onSubmit={e=>{e.preventDefault();submit();}}>
 {dialog==='name'&&<label className="answer-field"><span>Фамилия и имя</span><input autoFocus required autoComplete="name" maxLength={160} value={nameDraft} onChange={e=>setNameDraft(e.target.value)} placeholder="Иванов Иван"/></label>}
 {dialog==='login'&&<label className="answer-field"><span>Новый логин</span><input autoFocus required minLength={3} maxLength={32} pattern="[A-Za-z][A-Za-z0-9_]{2,31}" value={username} onChange={e=>setUsername(e.target.value)}/></label>}
 {dialog!=='topup'&&dialog!=='name'&&<label className="answer-field"><span>{dialog==='password'?'Старый пароль':'Текущий пароль'}</span><PasswordInput autoFocus={dialog==='password'} required autoComplete="current-password" value={password} onChange={e=>setPassword(e.target.value)}/></label>}
 {dialog==='password'&&<label className="answer-field"><span>Новый пароль</span><PasswordInput required minLength={8} maxLength={128} autoComplete="new-password" placeholder="От 8 символов" value={newPassword} onChange={e=>setNewPassword(e.target.value)}/></label>}
 {dialog==='topup'&&<><p className="muted">Виртуальные деньги поступят в общий кошелёк. Просроченная аренда и пеня могут оплатиться сразу.</p><label className="answer-field"><span>Сумма, ₽</span><input autoFocus required type="number" min="0.01" max="10000000" step="0.01" value={amount} onChange={e=>setAmount(e.target.value)}/></label></>}
 <div className="dialog-actions"><Button variant="secondary" disabled={busy} onClick={close}>Отмена</Button><Button type="submit" busy={busy}>{dialog==='topup'?'Пополнить':'Сохранить'}</Button></div></form></Dialog></>;
}
export { Interview } from './InterviewLive';
export function ContractPage({deal,busy,onConfirm,onRevise}:{aiLive?:boolean;deal:Deal;login:string;onLogin:()=>void;busy:boolean;onConfirm:(recipient:string)=>void;onRevise:()=>void}) {
 const fullName=useSigningName();
 const [agreed,setAgreed]=useState(false);
 const valid=deal.verification?.valid;
 useEffect(()=>setAgreed(false),[deal.version,deal.recipient_login]);
 return <><PageHeading title="Проверьте и подпишите договор" subtitle={`Получатель: @${deal.recipient_login}`}/>
  <div className="approval-grid signing-layout"><Rules deal={deal}/><aside className="panel signing-panel signature-action-panel">
   <span className={`badge ${valid?'green':'amber'}`}>{valid?'Проверен · готов к подписи':'Нужны исправления'}</span>
   <h2>Ваша подпись</h2><SigningIdentity name={fullName}/>
   {!valid&&<Notice tone="danger">Исправьте условия перед отправкой.</Notice>}
   {deal.issues.filter(issue=>!issue.resolution).map(issue=><Notice tone="amber" key={issue.issue_id}>{issue.message}</Notice>)}
   <label className="checkbox-label"><input type="checkbox" checked={agreed} disabled={busy} onChange={e=>setAgreed(e.target.checked)}/><span>Условия и получатель верны. Согласен с запуском после второй подписи.</span></label>
   <Button disabled={!fullName||!agreed||!valid||!deal.recipient_login} busy={busy} onClick={()=>onConfirm(deal.recipient_login!)}>Подписать и отправить</Button>
   
   <span className="signing-next">{'Сейчас деньги не списываются. После второй подписи сумма перейдёт из кошелька плательщика на виртуальный счёт сделки.'}</span>
   <Button variant="ghost" disabled={busy} onClick={onRevise}>Изменить условия</Button>
  </aside></div></>;
}

export function WaitingPage({deal,busy,onOpen,onCopy,onParty}:{deal:Deal;busy:boolean;onOpen:()=>void;onCopy:()=>void;onParty:()=>void}) {
 const started=!!deal.server?.simulation_id;
 const ready=new Set(deal.approvals.filter(a=>a.version===deal.version).map(a=>a.party_id)).size===2;
 const recipient=deal.recipient_login;
 const viewerIsRecipient=deal.server?.viewer_party_id===deal.server?.recipient_id;
 const sentAt=deal.server?.sent_at;
 return <><PageHeading title={started?'Договор запущен':ready?'Договор подписан':'Договор отправлен'} subtitle={sentAt?`Получатель @${recipient} · ${signatureDate(sentAt)}`:`Получатель @${recipient}`}/>
  <div className="approval-grid signing-layout"><Rules deal={deal}/><aside className="panel signing-panel sent-status">
   <div className="confirmation-status-heading"><span className={`badge ${ready?'green':'amber'}`}>{ready?'Две подписи':'Ожидает подписи'}</span><h2>{started?'Договор уже запущен':ready?'Нужно завершить подписание':viewerIsRecipient?'Подпишите договор':`Подпись @${recipient}`}</h2></div>
   <div className="confirmation-status-actions">{started?<Button onClick={onOpen}>К сделке</Button>:<>{viewerIsRecipient?<Button busy={busy} onClick={onParty}>{ready?'Завершить подписание':'Проверить и подписать'}</Button>:<p className="waiting-hint">{ready?'Получателю нужно повторно подтвердить подписание для запуска договора.':'Ждём подпись получателя. Вторая подпись запустит договор и переведёт сумму на виртуальный счёт сделки.'}</p>}{!ready&&<Button variant="secondary" disabled={busy} onClick={onCopy}>Скопировать ссылку</Button>}</>}</div>
  </aside></div></>;
}

export function PartyPage({deal,login,busy,onLogin,onConfirm}:{deal:Deal;login:string;busy:boolean;onLogin:()=>void;onConfirm:()=>void}) {
 const fullName=useSigningName();
 const [agreed,setAgreed]=useState(false);
 const mine=login===deal.recipient_login;
 const approved=!!deal.server?.simulation_id&&deal.approvals.some(a=>a.party_id===deal.server?.recipient_id&&a.version===deal.version);
 const valid=!!deal.verification?.valid;
 const reserve=(deal.contract?.payments[0].amount_minor||0)+(deal.contract?.deposit_minor||0);
 const payer=deal.server?.contract?.parties?.find((p:any)=>p.role==='payer');
 const source=deal.server?.viewer_role==='payer'?'из вашего кошелька':`из кошелька ${partyRole(deal.template,'payer').toLowerCase()}${payer?.login?` @${payer.login}`:''}`;
 return <><PageHeading title="Вам отправили договор" subtitle={`От @${deal.creator_login}`}/>
  <div className="approval-grid signing-layout"><Rules deal={deal}/><aside className="panel signing-panel signature-action-panel">
   <span className={`badge ${approved?'green':'amber'}`}>{approved?'Вы подписали':'Нужна ваша подпись'}</span>
   <h2>{approved?'Подпись сохранена':'Подписать и начать'}</h2>
   {!approved&&<div className="signing-reserve"><span>Сразу на виртуальный счёт сделки {source}</span><strong>{money(reserve)}</strong></div>}
   {mine?<><SigningIdentity name={fullName}/>{!approved&&<label className="checkbox-label"><input type="checkbox" checked={agreed} disabled={busy} onChange={e=>setAgreed(e.target.checked)}/><span>Я согласен с условиями, запуском договора и резервированием указанной суммы.</span></label>}
    <Button busy={busy} disabled={!approved&&(!agreed||!fullName||!valid)} onClick={()=>{if(approved)window.location.hash=`/deal/${deal.deal_id}/${deal.server?.simulation_id?'emulator':'waiting'}`;else onConfirm();}}>{approved?'К договору':'Подписать и начать'}</Button>
    {!approved&&<span className="signing-next">После подписи договор начнётся. Оплата останется на виртуальном счёте сделки до подтверждения {deal.template==='rental'?'ключей и заселения':deal.template==='sale'?'получения товара':'приёмки работы'}.</span>}
   </>:<><p>Договор адресован @{deal.recipient_login}.</p><Button onClick={onLogin}>Сменить аккаунт</Button></>}
  </aside></div></>;
}
export { Emulator } from './Execution';
export { Prompt } from './Creation';
