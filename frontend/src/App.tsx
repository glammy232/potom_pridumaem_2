import {ContractStageActions} from './components/ContractStageActions';
import {DraftUpdates} from './components/DraftUpdates';
import {HeaderMenus} from './components/HeaderMenus';
import LiveMarketplace from './features/marketplace/LiveMarketplace';
import { createElement, useCallback, useEffect, useRef, useState } from 'react';
import { MessageCircle, Search, Check, ChevronDown, Info, ShieldCheck, UsersRound, X, House, Files, UserRound } from 'lucide-react';
import { api, auth, request } from './api/http';
import type { FinanceOverview } from './api/finance';
import type { Deal, Role, Scenario, Snapshot, Template } from './api/types';
import { Button, Dialog, ErrorState, IconTile, Loading, Notice, Stepper } from './components/ui';
import Home from './pages/Home';
import { pageFor, executionRedirect } from './api/navigation';
import { AuthScreen, Profile, Interview, Prompt, ContractPage, PartyPage, WaitingPage, Emulator } from './pages/Live';
import { normalizeLogin, readSession, writeSession, readTheme, validLogin, type Theme } from './session';

function readRoute() { const p = window.location.hash.replace(/^#\/?/, '').split('/'); return { kind: p[0] || 'home', id: p[0] === 'deal' ? p[1] : undefined, page: p[0] === 'deal' ? p[2] || 'contract' : p[0], template: (['rental', 'sale', 'service'].includes(p[1]) ? p[1] : 'rental') as Template, example: p[2] === 'example' }; }
const navigate = (path: string) => { const keep=window.location.hash.startsWith('#/chats') && path.startsWith('/chats');window.location.hash = path;if(!keep)window.scrollTo({ top: 0, behavior: 'instant' }); };


export default function App() {
  const [route, setRoute] = useState(readRoute); const [deals, setDeals] = useState<Deal[]>([]); const [deal, setDeal] = useState<Deal | null>(null); const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [namePrompt,setNamePrompt]=useState(false),[nameDraft,setNameDraft]=useState(''),[nameBusy,setNameBusy]=useState(false),[nameError,setNameError]=useState('');
  const [finance, setFinance] = useState<FinanceOverview | null>(null);
  const [loading, setLoading] = useState(true); const [busy, setBusy] = useState(false); const [loadError, setLoadError] = useState(''); const [actionError, setActionError] = useState(''); const [toast, setToast] = useState(''); const [retry, setRetry] = useState(0);
  const [role, setRole] = useState<Role>('payee'); const [reset, setReset] = useState(false); const busyRef = useRef(false);
  const [login, setLogin] = useState(''); const [sessionReady, setSessionReady] = useState(false);
  const [virtualTime,setVirtualTime]=useState('');
  useEffect(()=>{if(!login || !['new','deal'].includes(route.kind))return;let stopped=false,pending=false;const load=async()=>{if(pending)return;pending=true;try{const v=await request('/context');if(!stopped)setVirtualTime(v.virtual_time);}catch{}finally{pending=false;}};void load();const t=setInterval(load,1000);return()=>{stopped=true;clearInterval(t);};},[login,route.kind]);
  const [aiLive, setAiLive] = useState(false);
  const [theme, setTheme] = useState<Theme>(readTheme);
  const [seen, setSeen] = useState<string[]>(() => { try { const value = JSON.parse(readSession('seen-deals') || '[]'); return Array.isArray(value) ? value.filter(v => typeof v === 'string') : []; } catch { return []; } });
  const returnTo = useRef('');
  const requireLogin = () => { returnTo.current = window.location.hash.replace(/^#/, '') || '/deals'; navigate('/profile'); };
  const incoming = deals.filter(d => d.recipient_login === login && !!login);
  const unread = incoming.filter(d => !d.server?.read_at && !seen.includes(`${login}:${d.deal_id}:${d.version}`)).length;
  const visibleDeals = deals.filter(d => (!d.sender_login && (!d.creator_login || d.creator_login === login)) || d.sender_login === login || d.recipient_login === login);
  useEffect(() => { fetch('/health').then(r => r.json()).then(v => setAiLive(v.data?.ai_provider === 'gigachat')).catch(() => {}); }, []);
  useEffect(() => { auth.me().then(user => setLogin(user?.login || '')).catch(() => setLogin('')).finally(() => setSessionReady(true)); const timer = setInterval(() => { auth.me().then(user => setLogin(user?.login || '')).catch(() => setLogin('')); }, 10000); return () => clearInterval(timer); }, []);
  useEffect(() => {
    writeSession('ui-theme', theme);
    const media = window.matchMedia('(prefers-color-scheme: dark)');
    const apply = () => { document.documentElement.dataset.theme = theme === 'system' ? (media.matches ? 'dark' : 'light') : theme; };
    apply(); media.addEventListener('change', apply); return () => media.removeEventListener('change', apply);
  }, [theme]);
  useEffect(() => { const change = () => { setRoute(readRoute()); setActionError(''); }; window.addEventListener('hashchange', change); return () => window.removeEventListener('hashchange', change); }, []);
  useEffect(() => { if(login && ['login','register'].includes(route.kind)) navigate('/'); }, [login,route.kind]);
  useEffect(() => { if (!toast) return; const timer = setTimeout(() => setToast(''), 4500); return () => clearTimeout(timer); }, [toast]);
  useEffect(() => {
    let cancelled = false; setLoading(true); setLoadError(''); setDeal(null); setSnapshot(null);
    (async () => {
      try { const list = login ? await api.listDeals() : []; const finances = login && route.kind === 'home' ? await api.finance(login) : null; const current = login && route.id ? await api.getDeal(route.id) : null; const snap = current && route.page === 'emulator' && current.contract && current.approvals.length === 2 ? await api.snapshot(current) : null; if (!cancelled) { setDeals(list); setFinance(finances); setDeal(current); setSnapshot(snap); } }
      catch (e) { if (!cancelled) setLoadError(e instanceof Error ? e.message : 'Не удалось загрузить данные.'); }
      finally { if (!cancelled) setLoading(false); }
    })();
    return () => { cancelled = true; };
  }, [route.kind, route.id, route.page, retry, login]);
  useEffect(() => { if (!login) return; const timer = setInterval(async () => { try { const list = await api.listDeals(); setDeals(list); if (route.kind === 'home') setFinance(await api.finance(login)); if (route.id && ['waiting', 'party', 'emulator'].includes(route.page)) { const d = await api.getDeal(route.id); setDeal(d); if (d.server?.simulation_id) setSnapshot(await api.snapshot(d)); } } catch { /* Keep current input and expose errors on the next action. */ } }, 5000); return () => clearInterval(timer); }, [login, route.kind, route.id, route.page]);
  useEffect(() => { if (deal && executionRedirect(deal, route.page)) navigate(`/deal/${deal.deal_id}/emulator`); }, [deal, route.page]);
  const perform = useCallback(async (action: () => Promise<Deal>, next?: (d: Deal) => void) => {
    if (busyRef.current) return false; busyRef.current = true; setBusy(true); setActionError('');
    try { const d = await action(); setDeal(d); if (d.server?.simulation_id) setSnapshot(await api.snapshot(d)); try { setDeals(await api.listDeals()); } catch { setToast('Изменения сохранены. Список обновится автоматически.'); } next?.(d); return true; }
    catch (e) { setActionError(e instanceof Error ? e.message : 'Не удалось выполнить действие. Попробуйте ещё раз.'); return false; }
    finally { busyRef.current = false; setBusy(false); }
  }, []);
  const open = (d: Deal) => {
    if (login && d.recipient_login === login) {
      const key = `${login}:${d.deal_id}:${d.version}`;
      if (!seen.includes(key)) { const next = [...seen, key]; setSeen(next); writeSession('seen-deals', JSON.stringify(next)); }
      if (['awaiting_approval', 'verified'].includes(d.status)) { setRole('payer'); navigate(`/deal/${d.deal_id}/party`); return; }
    }  navigate(`/deal/${d.deal_id}/${pageFor(d)}`); };
  const home = () => navigate('/');
  const copy = async (id = deal?.deal_id) => { try { await navigator.clipboard.writeText(`${window.location.origin}/#/deal/${id}/party`); setToast('Ссылка на договор скопирована'); } catch { setActionError('Браузер не разрешил копирование. Выделите ссылку и скопируйте её вручную.'); } };
  const start = (scenario: Scenario = 'success') => { if (deal) perform(() => api.start(deal.deal_id, scenario), d => { navigate(`/deal/${d.deal_id}/emulator`); }); };
  const stage = route.kind === 'new' ? 0 : route.page === 'interview' ? 1 : route.page === 'contract' ? 2 : route.page === 'emulator' ? 4 : 3;
  const showHome = route.kind === 'home' || route.kind === 'deals';
  const showMarketplace = ['listings','listing','chats','compose'].includes(route.kind);
  const showWorkflow = !showHome && !showMarketplace && route.kind !== 'profile';
  let content;
  if (loading) content = <Loading />;
  else if (loadError) content = <ErrorState message={loadError} onRetry={() => setRetry(v => v + 1)} onHome={home} />;
  else if (route.kind === 'profile') content = <Profile initialTab={window.location.hash.includes('/appearance')?'appearance':'account'} onContinue={()=>{const target=sessionStorage.getItem('profile-return');sessionStorage.removeItem('profile-return');if(target)window.location.hash=target;else home();}} login={login} theme={theme} onTheme={setTheme} onLogin={value => { if (!validLogin(value)) return; const normalized = normalizeLogin(value); setLogin(normalized); writeSession('demo-login', normalized); setToast(`Вы вошли как ${normalized}`); if (returnTo.current) { navigate(returnTo.current); returnTo.current = ''; } }} onLogout={() => { setLogin(''); writeSession('demo-login', ''); setRole('payee'); setToast('Вы вышли из аккаунта'); home(); }} />;
  else if (showMarketplace) content = login ? <LiveMarketplace key={login} route={window.location.hash.replace(/^#/, '')} navigate={navigate}/> : <section className="panel empty-state"><h2>Войдите в аккаунт</h2><Button onClick={requireLogin}>Войти или зарегистрироваться</Button></section>;
  else if (showHome) content = <Home onRemoved={()=>{setRetry(v=>v+1);setToast('Договор удалён');}} key={login} finance={finance} mode={route.kind === 'deals' ? 'deals' : 'home'} deals={visibleDeals} login={login} unread={unread} onCreate={(t, example) => navigate(`/new/${t}${example ? '/example' : ''}`)} onOpen={open} />;
  else if (route.kind === 'new') content = <Prompt virtualTime={virtualTime} aiLive={aiLive} template={route.template} example={route.example} onTemplate={t => navigate(`/new/${t}${route.example ? '/example' : ''}`)} onBack={home} busy={busy} onSubmit={(text,creatorRole,title) => { if (!login) { requireLogin(); return; } setRole('payee'); perform(() => api.createDeal(route.template, text, login,creatorRole,title), d => { sessionStorage.removeItem('new-deal-title');for(const r of ['payer','payee'])sessionStorage.removeItem(`prompt-${route.template}-${r}`); navigate(`/deal/${d.deal_id}/interview`); }); }} />;
  else if (!login) content = <section className="panel empty-state"><h2>Войдите в аккаунт</h2><Button onClick={requireLogin}>Войти или зарегистрироваться</Button></section>;
  else if (!deal) content = <ErrorState message="Такой страницы нет. Выберите сделку из списка." onRetry={() => setRetry(v => v + 1)} onHome={home} />;
  else if(deal.server?.offer_closed) content=<section className="panel"><h1>{deal.title}</h1><p>{deal.server.offer_closed==='withdrawn'?'Предложение отозвано':'Предложение отклонено'}</p><p>Эта версия закрыта для подписания. Резерв не создавался.</p><Button onClick={()=>navigate('/deals')}>К договорам</Button></section>;
  else if (route.page === 'interview') content = <Interview virtualTime={virtualTime} error={actionError} aiLive={aiLive} key={deal.deal_id} onSaveTerms={body=>perform(async()=>{await request(`/deals/${deal.deal_id}/terms`,body);return api.getDeal(deal.deal_id);})} onAnswers={answers => perform(() => api.answerFields(deal.deal_id, answers, deal.version))} deal={deal} busy={busy} onSend={text => perform(() => api.message(deal.deal_id, text))} onGenerate={(recipient,confirmation) => perform(() => api.generate(deal.deal_id, deal.version, recipient,confirmation), d => navigate(`/deal/${d.deal_id}/contract`))} onBack={home} />;
  else if (!deal.contract) content = <section className="panel empty-state"><IconTile icon={Info} /><h2>Сначала уточним условия</h2><p>Для просмотра договора нужно завершить интервью и сформировать правила сделки.</p><Button onClick={() => navigate(`/deal/${deal.deal_id}/interview`)}>Продолжить интервью</Button></section>;
  else if (route.page === 'contract') content = <ContractPage aiLive={aiLive} key={`${deal.deal_id}-${deal.version}`} deal={deal} login={login} onLogin={requireLogin} busy={busy} onConfirm={recipient => { setRole('payee'); perform(() => api.sendDeal(deal.deal_id, login, recipient, deal.version), d => navigate(`/deal/${d.deal_id}/waiting`)); }} onRevise={() => navigate(`/deal/${deal.deal_id}/interview/review`)} />;
  else if (route.page === 'waiting') content = <WaitingPage deal={deal} busy={busy} onCopy={() => copy()} onParty={() => { setRole('payer'); navigate(`/deal/${deal.deal_id}/party`); }} onOpen={() => navigate(`/deal/${deal.deal_id}/emulator`)} />;
  else if (route.page === 'party') content = <PartyPage login={login} onLogin={requireLogin} key={`${deal.deal_id}-${deal.version}`} deal={deal} busy={busy} onConfirm={() => { setRole('payer'); perform(() => api.approve(deal.deal_id, 'payer', deal.version, login), d => navigate(`/deal/${d.deal_id}/${d.server?.simulation_id?'emulator':'waiting'}`)); }} />;
  else if (route.page === 'emulator') content = snapshot ? <Emulator virtualTime={virtualTime} deal={deal} snapshot={snapshot} busy={busy} onScenario={s => { perform(() => api.start(deal.deal_id, s), () => setToast('Открыт новый демонстрационный прогон')); }} onNext={() => perform(() => api.step(deal.deal_id))} onReset={() => setReset(true)} onHome={home} /> : <section className="panel empty-state"><IconTile icon={UsersRound} /><h2>Нужно согласие обеих сторон</h2><p>Эмуляция доступна только для проверенной и подтверждённой версии контракта.</p><Button onClick={() => navigate(`/deal/${deal.deal_id}/waiting`)}>К подтверждению</Button></section>;
  else content = <ErrorState message="Такой страницы нет." onRetry={home} onHome={home} />;
  if (!sessionReady) return <Loading />;
  if (!login && route.kind === 'home') return <div className="app-shell ps-public-landing">
    <header className="app-header"><div className="header-inner ps-public-header">
      <a className="brand" href="#/" aria-label="PayScrow — главная"><img className="brand-logo" src="/payscrow-logo.svg" width={40} height={40} alt=""/><span>PayScrow</span></a>
      <a className="ps-public-login" href="#/login" onClick={event=>{event.preventDefault();navigate('/login');}}>Войти</a>
    </div></header>
    <main className="main-content home-content" id="main-content">{createElement('payscrow-welcome')}</main>
  </div>;
  if (!login) return <AuthScreen key={route.kind} initialRegister={route.kind==='register'} onBack={['login','register'].includes(route.kind)?home:undefined} onLogin={(value,registered)=>{setToast('');setActionError('');setLogin(value);setRetry(v=>v+1);if(registered||(!route.id&&route.kind!=='new')) home();}} />;
  return <div className={`app-shell ${route.kind==='chats'?'is-chat':''}`}><header className="app-header"><div className="header-inner"><button className="brand" onClick={home} aria-label="PayScrow — главная"><img className="brand-logo" src="/payscrow-logo.svg" width="40" height="40" alt="" /><span>PayScrow</span></button><nav className="live-primary-nav" aria-label="Разделы"><button onClick={home} aria-current={route.kind==='home'?'page':undefined}>Главная</button><button className="nav-contracts" onClick={()=>navigate('/deals')} aria-current={['deals','deal'].includes(route.kind)?'page':undefined}>Мои договоры{unread>0?' · '+(unread>99?'99+':unread):''}</button><button onClick={()=>navigate('/listings/public')} aria-current={['listing','listings'].includes(route.kind)?'page':undefined}>Объявления</button><button onClick={()=>navigate('/chats')} aria-current={route.kind==='chats'?'page':undefined}>Чаты</button></nav><HeaderMenus login={login} navigate={navigate}/></div></header><nav className="mobile-navigation" aria-label="Основное меню на телефоне"><button onClick={home} aria-current={route.kind==='home'?'page':undefined}><House size={23}/><span>Главная</span></button><button onClick={()=>navigate('/deals')} aria-current={route.kind==='deals'||route.kind==='deal'?'page':undefined}><span className="mobile-nav-icon"><Files size={23}/>{unread>0&&<b aria-label={`${unread} новых договоров`}>{unread}</b>}</span><span>Сделки</span></button><button onClick={()=>navigate('/listings/public')} aria-current={['listing','listings'].includes(route.kind)?'page':undefined}><Search size={23}/><span>Объявления</span></button><button onClick={()=>navigate('/chats')} aria-current={route.kind==='chats'?'page':undefined}><MessageCircle size={23}/><span>Чаты</span></button><button onClick={()=>navigate('/profile')} aria-current={route.kind==='profile'?'page':undefined}><UserRound size={23}/><span>Профиль</span></button></nav><main className={`main-content ${showHome ? 'home-content' : ''} ${route.kind==='chats'?'chat-content':''}`} id="main-content">{showWorkflow && <div className="workflow-top"><Stepper stage={stage} /></div>}{actionError && <div className="action-error" role="alert"><Notice tone="danger" icon={Info}>{actionError}{/средств|кошел|баланс/i.test(actionError)&&<a className="button secondary" href="#/profile/topup" onClick={()=>sessionStorage.setItem('profile-return',window.location.hash)}>Пополнить кошелёк</a>}</Notice><button className="icon-button" onClick={() => setActionError('')} aria-label="Закрыть сообщение"><X size={16} /></button></div>}{route.kind==='deal'&&route.page==='interview'&&route.id&&<DraftUpdates id={route.id} onApplied={()=>setRetry(v=>v+1)}/>}{route.kind==='deal'&&deal&&!deal.server?.simulation_id&&!deal.server?.offer_closed&&<ContractStageActions deal={deal} onChanged={removed=>{if(removed)navigate('/deals');setRetry(v=>v+1);}}/>}{content}</main><footer className="app-footer"><span><ShieldCheck size={15} />Учебный проект по кейсу «Программируемый цифровой рубль»</span></footer>{toast && <div className="toast" role="status"><span><Check size={17} /></span>{toast}</div>}<Dialog open={namePrompt} onClose={()=>{if(!nameBusy)setNamePrompt(false);}} title="Как вас указать в договоре?">{nameError&&<Notice tone="danger">{nameError}</Notice>}<form className="account-form" onSubmit={async e=>{e.preventDefault();setNameBusy(true);setNameError('');try{await request('/me/profile',{full_name:nameDraft.trim()});setNamePrompt(false);setNameDraft('');setToast('Фамилия и имя сохранены');}catch(e){setNameError((e as Error).message);}finally{setNameBusy(false);}}}><label className="answer-field">Фамилия и имя<input autoFocus required autoComplete="name" maxLength={160} value={nameDraft} onChange={e=>setNameDraft(e.target.value)} placeholder="Иванов Иван"/></label><div className="dialog-actions"><Button variant="secondary" disabled={nameBusy} onClick={()=>setNamePrompt(false)}>Позже</Button><Button type="submit" busy={nameBusy}>Сохранить</Button></div></form></Dialog><Dialog open={reset} onClose={() => setReset(false)} title="Начать сценарий заново?"><p className="muted">Демонстрация вернётся к первому событию. Условия и подтверждения договора сохранятся.</p><div className="dialog-actions"><Button variant="secondary" onClick={() => setReset(false)}>Продолжить просмотр</Button><Button onClick={() => { setReset(false); start(deal?.scenario); }}>Начать заново</Button></div></Dialog></div>;
}
