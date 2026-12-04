import { useCallback, useEffect, useRef, useState } from 'react';
import { Check, CheckCheck, ChevronDown, FlaskConical, Info, ShieldCheck, UsersRound, X, House, Files, UserRound } from 'lucide-react';
import { api, auth, request } from './api/http';
import type { FinanceOverview } from './api/finance';
import type { Deal, Role, Scenario, Snapshot, Template } from './api/types';
import { Button, Dialog, ErrorState, IconTile, Loading, Notice, Stepper } from './components/ui';
import Home from './pages/Home';
import { AuthScreen, Profile, Interview, Prompt, ContractPage, PartyPage, WaitingPage, Emulator } from './pages/Live';
import { normalizeLogin, readSession, writeSession, readTheme, validLogin, type Theme } from './session';

function readRoute() { const p = window.location.hash.replace(/^#\/?/, '').split('/'); return { kind: p[0] || 'home', id: p[0] === 'deal' ? p[1] : undefined, page: p[0] === 'deal' ? p[2] || 'contract' : p[0], template: (['rental', 'sale', 'service'].includes(p[1]) ? p[1] : 'rental') as Template, example: p[2] === 'example' }; }
const navigate = (path: string) => { window.location.hash = path; window.scrollTo({ top: 0, behavior: 'instant' }); };
function pageFor(deal: Deal) { if (['active', 'disputed', 'completed', 'cancelled', 'defaulted'].includes(deal.status)) return 'emulator'; if (['awaiting_approval', 'ready'].includes(deal.status)) return 'waiting'; if (['interviewing', 'draft'].includes(deal.status)) return 'interview'; return 'contract'; }

export default function App() {
  const [route, setRoute] = useState(readRoute); const [deals, setDeals] = useState<Deal[]>([]); const [deal, setDeal] = useState<Deal | null>(null); const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [namePrompt,setNamePrompt]=useState(false),[nameDraft,setNameDraft]=useState(''),[nameBusy,setNameBusy]=useState(false),[nameError,setNameError]=useState('');
  const [finance, setFinance] = useState<FinanceOverview | null>(null);
  const [loading, setLoading] = useState(true); const [busy, setBusy] = useState(false); const [loadError, setLoadError] = useState(''); const [actionError, setActionError] = useState(''); const [toast, setToast] = useState(''); const [retry, setRetry] = useState(0);
  const [role, setRole] = useState<Role>('payee'); const [reset, setReset] = useState(false); const busyRef = useRef(false);
  const [login, setLogin] = useState(''); const [sessionReady, setSessionReady] = useState(false);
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
  const showWorkflow = !showHome && route.kind !== 'profile';
  let content;
  if (loading) content = <Loading />;
  else if (loadError) content = <ErrorState message={loadError} onRetry={() => setRetry(v => v + 1)} onHome={home} />;
  else if (route.kind === 'profile') content = <Profile onContinue={()=>{const target=sessionStorage.getItem('profile-return');sessionStorage.removeItem('profile-return');if(target)window.location.hash=target;else home();}} login={login} theme={theme} onTheme={setTheme} onLogin={value => { if (!validLogin(value)) return; const normalized = normalizeLogin(value); setLogin(normalized); writeSession('demo-login', normalized); setToast(`Вы вошли как ${normalized}`); if (returnTo.current) { navigate(returnTo.current); returnTo.current = ''; } }} onLogout={() => { setLogin(''); writeSession('demo-login', ''); setRole('payee'); setToast('Вы вышли из аккаунта'); }} />;
  else if (showHome) content = <Home onRemoved={()=>{setRetry(v=>v+1);setToast('Договор удалён');}} key={`${route.kind}-${login}`} finance={finance} mode={route.kind === 'deals' ? 'deals' : 'home'} deals={visibleDeals} login={login} unread={unread} onCreate={(t, example) => navigate(`/new/${t}${example ? '/example' : ''}`)} onOpen={open} />;
  else if (route.kind === 'new') content = <Prompt aiLive={aiLive} template={route.template} example={route.example} onTemplate={t => navigate(`/new/${t}${route.example ? '/example' : ''}`)} onBack={home} busy={busy} onSubmit={(text,creatorRole,title) => { if (!login) { requireLogin(); return; } setRole('payee'); perform(() => api.createDeal(route.template, text, login,creatorRole,title), d => { sessionStorage.removeItem('new-deal-title'); navigate(`/deal/${d.deal_id}/interview`); }); }} />;
  else if (!login) content = <section className="panel empty-state"><h2>Войдите в аккаунт</h2><Button onClick={requireLogin}>Войти или зарегистрироваться</Button></section>;
  else if (!deal) content = <ErrorState message="Такой страницы нет. Выберите сделку из списка." onRetry={() => setRetry(v => v + 1)} onHome={home} />;
  else if (route.page === 'interview') content = <Interview error={actionError} aiLive={aiLive} key={`${deal.deal_id}-${deal.version}`} onAnswers={answers => perform(() => api.answerFields(deal.deal_id, answers, deal.version))} deal={deal} busy={busy} onSend={text => perform(() => api.message(deal.deal_id, text))} onGenerate={(recipient,confirmation) => perform(() => api.generate(deal.deal_id, deal.version, recipient,confirmation), d => navigate(`/deal/${d.deal_id}/contract`))} onBack={home} />;
  else if (!deal.contract) content = <section className="panel empty-state"><IconTile icon={Info} /><h2>Сначала уточним условия</h2><p>Для просмотра договора нужно завершить интервью и сформировать правила сделки.</p><Button onClick={() => navigate(`/deal/${deal.deal_id}/interview`)}>Продолжить интервью</Button></section>;
  else if (route.page === 'contract') content = <ContractPage aiLive={aiLive} key={`${deal.deal_id}-${deal.version}`} deal={deal} login={login} onLogin={requireLogin} busy={busy} onConfirm={recipient => { setRole('payee'); perform(() => api.sendDeal(deal.deal_id, login, recipient, deal.version), d => navigate(`/deal/${d.deal_id}/waiting`)); }} onRevise={() => perform(() => api.revise(deal.deal_id), d => navigate(`/deal/${d.deal_id}/interview`))} />;
  else if (route.page === 'waiting') content = <WaitingPage deal={deal} busy={busy} onCopy={() => copy()} onParty={() => { setRole('payer'); navigate(`/deal/${deal.deal_id}/party`); }} onEmulate={() => start()} />;
  else if (route.page === 'party') content = <PartyPage login={login} onLogin={requireLogin} key={`${deal.deal_id}-${deal.version}`} deal={deal} busy={busy} onConfirm={() => { setRole('payer'); perform(() => api.approve(deal.deal_id, 'payer', deal.version, login), d => navigate(`/deal/${d.deal_id}/${d.server?.simulation_id?'emulator':'waiting'}`)); }} />;
  else if (route.page === 'emulator') content = snapshot ? <Emulator deal={deal} snapshot={snapshot} busy={busy} onScenario={s => { perform(() => api.start(deal.deal_id, s), () => setToast('Открыт новый демонстрационный прогон')); }} onNext={() => perform(() => api.step(deal.deal_id))} onReset={() => setReset(true)} onHome={home} /> : <section className="panel empty-state"><IconTile icon={UsersRound} /><h2>Нужно согласие обеих сторон</h2><p>Эмуляция доступна только для проверенной и подтверждённой версии контракта.</p><Button onClick={() => navigate(`/deal/${deal.deal_id}/waiting`)}>К подтверждению</Button></section>;
  else content = <ErrorState message="Такой страницы нет." onRetry={home} onHome={home} />;
  if (!sessionReady) return <Loading />;
  if (!login) return <AuthScreen onLogin={(value,registered)=>{setLogin(value);setRetry(v=>v+1);if(registered){setNamePrompt(true);home();}else if(!route.id&&route.kind!=='new')home();}} />;
  return <div className="app-shell"><header className="app-header"><div className="header-inner"><button className="brand" onClick={home} aria-label="PayScrow — главная"><span className="brand-symbol"><CheckCheck size={26} strokeWidth={2.4} /></span><span>PayScrow</span></button><span className="brand-divider" /><button className="product-name" onClick={home}>Программируемые платежи</button><div className="header-right"><span className="demo-badge"><FlaskConical size={15} /><span>Виртуальные средства</span></span><span className="header-divider" /><button className="profile profile-button" onClick={() => navigate('/profile')} aria-label="Открыть профиль"><span className="profile-avatar">{login ? login[0].toUpperCase() : 'Г'}</span><span>{login || 'Профиль'}</span><ChevronDown size={16} /></button></div></div></header><nav className="app-navigation" aria-label="Основное меню"><div><button onClick={home} aria-current={route.kind === 'home' ? 'page' : undefined}>Обзор</button><button className={unread ? 'has-unread' : ''} onClick={() => navigate('/deals')} aria-current={route.kind === 'deals' ? 'page' : undefined}>Мои сделки {unread > 0 ? <span className="unread-count" aria-label={`${unread} новых договоров`}>{unread}</span> : <span>{visibleDeals.length}</span>}</button></div></nav><nav className="mobile-navigation" aria-label="Основное меню на телефоне"><button onClick={home} aria-current={route.kind==='home'?'page':undefined}><House size={23}/><span>Главная</span></button><button onClick={()=>navigate('/deals')} aria-current={route.kind==='deals'||route.kind==='deal'||route.kind==='new'?'page':undefined}><span className="mobile-nav-icon"><Files size={23}/>{unread>0&&<b aria-label={`${unread} новых договоров`}>{unread}</b>}</span><span>Сделки</span></button><button onClick={()=>navigate('/profile')} aria-current={route.kind==='profile'?'page':undefined}><UserRound size={23}/><span>Профиль</span></button></nav><main className={`main-content ${showHome ? 'home-content' : ''}`} id="main-content">{showWorkflow && <div className="workflow-top"><button className="text-button" onClick={() => navigate('/deals')}>Мои сделки</button><Stepper stage={stage} /><span className="workflow-spacer" /></div>}{actionError && <div className="action-error" role="alert"><Notice tone="danger" icon={Info}>{actionError}</Notice><button className="icon-button" onClick={() => setActionError('')} aria-label="Закрыть сообщение"><X size={16} /></button></div>}{content}</main><footer className="app-footer"><span><ShieldCheck size={15} />Учебный проект по кейсу «Программируемый цифровой рубль»</span></footer>{toast && <div className="toast" role="status"><span><Check size={17} /></span>{toast}</div>}<Dialog open={namePrompt} onClose={()=>{if(!nameBusy)setNamePrompt(false);}} title="Как вас указать в договоре?">{nameError&&<Notice tone="danger">{nameError}</Notice>}<form className="account-form" onSubmit={async e=>{e.preventDefault();setNameBusy(true);setNameError('');try{await request('/me/profile',{full_name:nameDraft.trim()});setNamePrompt(false);setNameDraft('');setToast('Фамилия и имя сохранены');}catch(e){setNameError((e as Error).message);}finally{setNameBusy(false);}}}><label className="answer-field">Фамилия и имя<input autoFocus required autoComplete="name" maxLength={160} value={nameDraft} onChange={e=>setNameDraft(e.target.value)} placeholder="Иванов Иван"/></label><div className="dialog-actions"><Button variant="secondary" disabled={nameBusy} onClick={()=>setNamePrompt(false)}>Позже</Button><Button type="submit" busy={nameBusy}>Сохранить</Button></div></form></Dialog><Dialog open={reset} onClose={() => setReset(false)} title="Начать сценарий заново?"><p className="muted">Демонстрация вернётся к первому событию. Условия и подтверждения договора сохранятся.</p><div className="dialog-actions"><Button variant="secondary" onClick={() => setReset(false)}>Продолжить просмотр</Button><Button onClick={() => { setReset(false); start(deal?.scenario); }}>Начать заново</Button></div></Dialog></div>;
}
