import { useState, useEffect } from 'react';
import type { Deal, Template, Scenario, Snapshot } from '../api/types';
import { auth, request } from '../api/http';
import { parseRubles } from '../api/money';
import { Button, Dialog, Notice, PageHeading, fullDate, money } from '../components/ui';
import { PasswordInput } from '../components/PasswordInput';
import { signatureDate, partyRole } from '../components/ContractDocument';
import { SigningIdentity, useSigningName } from '../components/SigningIdentity';
import { Rules } from './Contract';
import { LogOut, Moon, Sun, Monitor } from 'lucide-react';
import type { Theme } from '../session';
export function AuthScreen({onLogin}:{onLogin:(login:string,registered:boolean)=>void}) {
 const [login,setLogin]=useState(''),[password,setPassword]=useState(''),[register,setRegister]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const [checked,setChecked]=useState({login:false,password:false});
 const loginError = !login.trim() ? 'Введите логин.' : !/^[A-Za-z][A-Za-z0-9_]{2,31}$/.test(login.trim()) ? '3–32 символа: латиница, цифры и _. Первый символ — буква.' : '';
 const passwordError = !password ? 'Введите пароль.' : password.length < 8 || password.length > 128 ? 'Пароль должен содержать от 8 до 128 символов.' : '';
 const switchMode=(value:boolean)=>{setRegister(value);setError('');setChecked({login:false,password:false});};
 return <div className="auth-shell"><main className="auth-content"><PageHeading title="Программируемые платежи" subtitle="Учебная платформа · виртуальные средства"/><section className="panel profile-panel"><h2 className="auth-form-title">{register?'Регистрация':'Вход'}</h2>{error&&<Notice tone="danger">{error}</Notice>}<form noValidate className="account-form" onSubmit={async e=>{e.preventDefault();setChecked({login:true,password:true});if(loginError||passwordError)return;setBusy(true);setError('');try{const user=await auth.login(login.trim(),password,register);setPassword('');onLogin(user.login,register);}catch(e){setError((e as Error).message);}finally{setBusy(false);}}}><label className="answer-field">Логин<input required autoComplete="username" value={login} onBlur={()=>setChecked(v=>({...v,login:true}))} aria-invalid={checked.login&&!!loginError} aria-describedby={checked.login&&loginError?'auth-login-error':undefined} onChange={e=>setLogin(e.target.value)}/>{checked.login&&loginError&&<small className="field-error" id="auth-login-error" role="alert">{loginError}</small>}</label><label className="answer-field">Пароль<PasswordInput required autoComplete={register?'new-password':'current-password'} value={password} onBlur={()=>setChecked(v=>({...v,password:true}))} aria-invalid={checked.password&&!!passwordError} aria-describedby={checked.password&&passwordError?'auth-password-error':undefined} onChange={e=>setPassword(e.target.value)}/>{checked.password&&passwordError&&<small className="field-error" id="auth-password-error" role="alert">{passwordError}</small>}</label><Button type="submit" busy={busy}>{register?'Создать аккаунт':'Войти'}</Button><button type="button" className="text-button auth-mode-switch" onClick={()=>switchMode(!register)}>{register?'Уже есть аккаунт? Войти':'Зарегистрироваться?'}</button></form></section></main></div>;
}
export function Profile({login,onLogin,onLogout,theme,onTheme,onContinue}:{onContinue:()=>void;login:string;onLogin:(login:string)=>void;onLogout:()=>void;theme:Theme;onTheme:(t:Theme)=>void}) {
 const [fullName,setFullName]=useState(''),[nameDraft,setNameDraft]=useState('');
 useEffect(()=>{auth.me().then(user=>setFullName(user?.full_name||'')).catch(()=>{});},[]);
 const [tab,setTab]=useState('account');
 const [dialog,setDialog]=useState<'password'|'login'|'topup'|'name'|null>(null);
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
 <section className="panel profile-panel">{tab==='account'?<><h2>Аккаунт</h2>{message&&<Notice>{message}</Notice>}
 <div className="account-summary-row"><div><small className="muted">Фамилия и имя</small><strong>{fullName||'Не заполнены'}</strong></div><Button variant="secondary" onClick={()=>open('name')}>{fullName?'Изменить':'Заполнить'}</Button></div>{sessionStorage.getItem('profile-return')&&<a className="text-button" href={sessionStorage.getItem('profile-return')!} onClick={()=>sessionStorage.removeItem('profile-return')}>Вернуться к договору</a>}<div className="account-summary-row"><div><small className="muted">Логин</small><strong>{login}</strong></div><button className="text-button" onClick={()=>open('login')}>Изменить</button></div>
 <div className="account-summary-row"><div><small className="muted">Пароль</small><strong aria-label="Пароль скрыт">••••••••</strong></div><Button variant="secondary" onClick={()=>open('password')}>Сменить пароль</Button></div>
 <div className="account-footer-actions"><Button variant="secondary" disabled={busy} onClick={async()=>{setBusy(true);try{await auth.logout();onLogout();}catch(e){setMessage((e as Error).message);}finally{setBusy(false);}}}><LogOut size={17}/>Выйти из аккаунта</Button><button className="text-button" onClick={()=>open('topup')}>Пополнить учебный счёт</button></div>
 </>:<><h2>Оформление</h2><div className="theme-options" role="group" aria-label="Тема оформления">{([{value:'light',label:'Светлая',Icon:Sun},{value:'dark',label:'Тёмная',Icon:Moon},{value:'system',label:'Как в системе',Icon:Monitor}] as const).map(({value,label,Icon})=><button key={value} className={theme===value?'selected':''} aria-pressed={theme===value} onClick={()=>onTheme(value)}><Icon size={22}/>{label}</button>)}</div></>}</section></div>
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
  <div className="approval-grid signing-layout"><Rules deal={deal}/><aside className="panel signing-panel">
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

export function WaitingPage({deal,busy,onEmulate,onCopy,onParty}:{deal:Deal;busy:boolean;onEmulate:()=>void;onCopy:()=>void;onParty:()=>void}) {
 const current=deal.server?.execution_context?.virtual_time;
 const start=deal.server?.contract?.execution_context?.initial_time;
 const past=deal.template==='rental'&&start&&current&&new Date(start)<new Date(current);
 const ready=deal.approvals.filter(a=>a.version===deal.version).length===2;
 const recipient=deal.recipient_login;
 const canStart=deal.server?.viewer_role==='payer';
 const [launch,setLaunch]=useState(false);
 const viewerIsRecipient=deal.server?.viewer_party_id===deal.server?.recipient_id;
 const sentAt=deal.server?.sent_at;
 const reserve=(deal.contract?.payments[0].amount_minor||0)+(deal.contract?.deposit_minor||0);
 return <><PageHeading title={ready?'Договор подписан':'Договор отправлен'} subtitle={sentAt?`Получатель @${recipient} · ${signatureDate(sentAt)}`:`Получатель @${recipient}`}/>
  <div className="approval-grid signing-layout"><Rules deal={deal}/><aside className="panel signing-panel sent-status">
   <div className="confirmation-status-heading"><span className={`badge ${ready?'green':'amber'}`}>{ready?'Две подписи':'Ожидает подписи'}</span><h2>{ready?'Готов к запуску':viewerIsRecipient?'Подпишите договор':`Подпись @${recipient}`}</h2></div>
   {past&&<Notice tone="amber">Дата начала прошла. Нужна новая версия с актуальной датой.</Notice>}
   {ready&&!past&&<div className="signing-reserve"><span>Резерв при запуске</span><strong>{money(reserve)}</strong></div>}
   <div className="confirmation-status-actions">{!past&&(ready?(canStart?<Button busy={busy} onClick={()=>setLaunch(true)}>Зарезервировать {money(reserve)} и запустить</Button>:<p className="waiting-hint">Деньги пока не зарезервированы. Запуск подтвердит {partyRole(deal.template,'payer').toLowerCase()}.</p>):viewerIsRecipient?<Button busy={busy} onClick={onParty}>Проверить и подписать</Button>:null)}{!ready&&!viewerIsRecipient&&<p className="waiting-hint">Ждём подпись получателя. Деньги пока не зарезервированы.</p>}{!ready&&<Button variant="secondary" disabled={busy} onClick={onCopy}>Скопировать ссылку</Button>}</div>
  </aside></div><Dialog open={launch} onClose={()=>{if(!busy)setLaunch(false);}} title="Зарезервировать деньги и запустить договор?"><div className="signing-reserve"><span>Из вашего кошелька → на виртуальный счёт сделки</span><strong>{money(reserve)}</strong></div><p>{deal.template==='rental'?`${money(deal.contract?.payments[0].amount_minor||0)} — первый месяц, ${money(deal.contract?.deposit_minor||0)} — залог.`:'Полная стоимость сделки.'} Деньги станут недоступны для других трат. Получатель получит оплату после вашего подтверждения {deal.template==='rental'?'ключей и заселения':deal.template==='sale'?'получения товара':'приёмки работы'}.</p><div className="dialog-actions"><Button variant="secondary" disabled={busy} onClick={()=>setLaunch(false)}>Отмена</Button><Button busy={busy} onClick={onEmulate}>Зарезервировать {money(reserve)}</Button></div></Dialog></>;
}

export function PartyPage({deal,login,busy,onLogin,onConfirm}:{deal:Deal;login:string;busy:boolean;onLogin:()=>void;onConfirm:()=>void}) {
 const fullName=useSigningName();
 const [agreed,setAgreed]=useState(false);
 const mine=login===deal.recipient_login;
 const approved=deal.approvals.some(a=>a.party_id===deal.server?.recipient_id&&a.version===deal.version);
 const valid=!!deal.verification?.valid;
 const reserve=(deal.contract?.payments[0].amount_minor||0)+(deal.contract?.deposit_minor||0);
 const payer=deal.server?.contract?.parties?.find((p:any)=>p.role==='payer');
 const source=deal.server?.viewer_role==='payer'?'из вашего кошелька':`из кошелька ${partyRole(deal.template,'payer').toLowerCase()}${payer?.login?` @${payer.login}`:''}`;
 return <><PageHeading title="Вам отправили договор" subtitle={`От @${deal.creator_login}`}/>
  <div className="approval-grid signing-layout"><Rules deal={deal}/><aside className="panel signing-panel">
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
