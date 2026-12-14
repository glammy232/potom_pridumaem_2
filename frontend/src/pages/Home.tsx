import type { ReactNode } from 'react';
import type { FinanceOverview } from '../api/finance';
import { Finance, FinanceSummary, ActivePayments } from '../components/Finance';
import { useState } from 'react';
import { Check, FilePlus2, Plus, ChevronRight } from 'lucide-react';
import type { Deal, Template } from '../api/types';
import { templateNames } from '../data/fixtures';
import { DealActions } from '../components/DealActions';
import { Badge, Button, money, templateIcons } from '../components/ui';

export default function Home({ deals, onCreate, onOpen, login, unread, finance, onRemoved, mode = 'home', headerTabs }: { headerTabs?: ReactNode; onRemoved:()=>void; finance: FinanceOverview | null; mode?: 'home' | 'deals'; deals: Deal[]; onCreate: (t: Template, example?: boolean) => void; onOpen: (d: Deal) => void; login: string; unread: number }) {
  const [template, setTemplate] = useState<Template>('rental');
  const [direction, setDirection] = useState<'incoming' | 'outgoing'>(unread ? 'incoming' : 'outgoing');
  const [filter, setFilter] = useState('all');
  const [sort,setSort]=useState('new');
  deals = [...deals].sort((a,b)=>(sort==='new'?1:-1)*(Date.parse(b.updated_at)-Date.parse(a.updated_at)));
  const incoming = deals.filter(d => !!login && d.recipient_login === login);
  const outgoing = deals.filter(d => !d.recipient_login || d.recipient_login !== login);
  const directed = direction === 'incoming' ? incoming : outgoing;
  const filtered = directed.filter(d => filter === 'all' || filter === 'draft' && ['draft', 'interviewing', 'verified', 'rejected'].includes(d.status) || filter === 'pending' && ['awaiting_approval', 'ready'].includes(d.status) || filter === 'active' && ['active', 'disputed'].includes(d.status) || filter === 'completed' && ['completed', 'cancelled', 'defaulted'].includes(d.status));
  return <>
    {mode === 'home' && <><section className="home-heading"><h1>Ваши сделки. <br/><span>Ваши правила.</span></h1><p>Договоритесь об условиях. Остальное — по правилам сделки.</p></section>
    {headerTabs}
    <section className="home-grid">
      <div className="panel template-panel"><div className="section-title"><h2>Новая сделка</h2></div><div className="template-options">{(['rental', 'sale', 'service'] as Template[]).map(t => { const Icon = templateIcons[t]; return <button key={t} className={`template-option ${t === template ? 'selected' : ''}`} onClick={() => setTemplate(t)} aria-pressed={t === template}><Icon size={25} strokeWidth={1.6} /><strong>{templateNames[t]}</strong><span>{t === 'rental' ? 'Ежемесячная оплата' : t === 'sale' ? 'Оплата после получения' : 'Оплата за результат'}</span><span className="radio-mark">{t === template && <Check size={12} />}</span></button>; })}</div><div className="button-row"><Button onClick={() => onCreate(template)}><Plus size={18} />Создать сделку</Button><Button variant="secondary" onClick={() => onCreate(template, true)}>Показать пример</Button></div></div>
      <div className="how-card home-finance-card"><h2>Ваш кошелёк</h2>{finance ? <FinanceSummary overview={finance} /> : <p className="muted">Загружаем остаток…</p>}</div>
    </section>
    {finance && <ActivePayments overview={finance} deals={deals} onOpen={onOpen} />}
    {finance && <Finance overview={finance} deals={deals} onOpen={onOpen} />}
    </>}{mode === 'deals' && <>
      <div className="page-heading"><div><h1>Мои сделки</h1></div><Button onClick={() => onCreate(template)}><Plus size={18} />Предложить сделку</Button></div>
      {headerTabs}<section className="deals-workspace" aria-label="Договоры">
        <div className="deal-directions" role="group" aria-label="Направление договоров">
          <button className={direction === 'outgoing' ? 'selected' : ''} aria-pressed={direction === 'outgoing'} onClick={() => setDirection('outgoing')}><span><strong>Исходящие</strong><span className="direction-count">{outgoing.length}</span></span></button>
          <button className={direction === 'incoming' ? 'selected' : ''} aria-pressed={direction === 'incoming'} onClick={() => setDirection('incoming')}><span><strong>Входящие</strong><span className="direction-count">{incoming.length}</span>{unread > 0 && <span className="direction-new">{unread} новых</span>}</span></button>
        </div>
        <div className="deals-list-toolbar"><label className="deal-status-filter"><span>Статус</span><select value={filter} onChange={e => setFilter(e.target.value)}>{[['all', 'Все статусы'], ['draft', 'Черновики'], ['pending', 'На согласовании'], ['active', 'Активные и спорные'], ['completed', 'Завершённые']].map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select></label></div>
        <div className="deal-sort"><select aria-label="Сортировка договоров" value={sort} onChange={e=>setSort(e.target.value)}><option value="new">Сначала новые</option><option value="old">Сначала старые</option></select></div><div className="panel deals-table"><div className="table-scroll deals-desktop"><table><thead><tr><th>Договор</th><th>{direction === 'incoming' ? 'От кого' : 'Кому'}</th><th>Сумма</th><th>Обновлён</th><th><span className="sr-only">Действия</span></th></tr></thead><tbody>{filtered.map(d => { const Icon = templateIcons[d.template]; return <tr key={d.deal_id} onClick={() => onOpen(d)}><td><div className="deal-cell"><span className={`deal-icon ${d.template}`}><Icon size={20} strokeWidth={1.6} /></span><div><button className="table-link" onClick={e => { e.stopPropagation(); onOpen(d); }}>{d.title}</button><Badge status={d.status} label={d.server?.offer_closed==='withdrawn'?'Предложение отозвано':d.server?.offer_closed==='declined'?'Предложение отклонено':undefined}/></div></div></td><td className="muted">{direction === 'incoming' ? d.sender_login || 'Инициатор' : d.recipient_login || (['draft', 'interviewing', 'verified', 'rejected'].includes(d.status) ? 'Ещё не отправлен' : 'Демо-участник')}</td><td><strong className="amount">{money(d.amount_minor)}</strong>{d.template === 'rental' && <small className="block muted">в месяц</small>}</td><td className="muted">{new Date(d.updated_at).toLocaleDateString('ru-RU', { day: 'numeric', month: 'short' })}</td><td><DealActions deal={d} onRemoved={onRemoved} onOpen={onOpen}/></td></tr>; })}</tbody></table></div><div className="deals-mobile">{filtered.map(d=>{const Icon=templateIcons[d.template];return <article className="mobile-deal" key={d.deal_id}><button className="mobile-deal-open" onClick={()=>onOpen(d)}><span className="deal-icon"><Icon size={24}/></span><span className="mobile-deal-name"><strong>{d.title}</strong><span className="mobile-deal-status"><Badge status={d.status} label={d.server?.offer_closed==='withdrawn'?'Предложение отозвано':d.server?.offer_closed==='declined'?'Предложение отклонено':undefined}/></span><small>{direction==='incoming'?`От ${d.sender_login||d.creator_login||'инициатора'}`:d.recipient_login?`Для ${d.recipient_login}`:'Ещё не отправлен'}</small></span><ChevronRight size={20}/><span className="mobile-deal-amount">{money(d.amount_minor)}{d.template==='rental'&&<small> / месяц</small>}</span></button>{(d.server?.can_delete||d.server?.sent_at||d.server?.simulation_id&&['active','disputed'].includes(d.status))&&<DealActions deal={d} onRemoved={onRemoved} onOpen={onOpen}/>}</article>;})}</div>{filtered.length === 0 && <div className="empty-inline"><FilePlus2 size={27} /><strong>{filter !== 'all' ? 'Нет договоров с таким статусом' : direction === 'incoming' ? 'Входящих договоров пока нет' : 'Исходящих договоров пока нет'}</strong><p>{filter !== 'all' ? 'Выберите другой статус или покажите все договоры.' : direction === 'incoming' ? (login ? 'Полученные по вашему логину договоры появятся здесь.' : 'Войдите в аккаунт, чтобы увидеть полученные договоры.') : ''}</p>{filter !== 'all' && <Button variant="secondary" onClick={() => setFilter('all')}>Все статусы</Button>}</div>}</div>
      </section>
    </>}
  </>;
}
