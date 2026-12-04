import { useState } from 'react';
import { ArrowDownLeft, ArrowUpRight, CalendarDays, ChevronDown, History, Info, LockKeyhole, Wallet } from 'lucide-react';
import type { Deal } from '../api/types';
import { daysUntil, fundingPlan, type FinanceEvent, type FinanceOverview } from '../api/finance';
import { Badge, Button, money } from './ui';

const dateLabel = (date: string) => new Date(date).toLocaleDateString('ru-RU', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' });
function relativeDate(event: FinanceEvent, asOf: string) {
  if (!event.due_at) return 'По условию договора';
  const days = daysUntil(event.due_at, asOf);
  if (event.conditional) return days < 0 ? 'Срок подтверждения прошёл' : `Подтверждение до ${dateLabel(event.due_at)}`;
  if (days < 0) return `Срок прошёл ${dateLabel(event.due_at)}`;
  if (!days) return 'Сегодня';
  if (days === 1) return 'Завтра';
  return days <= 3 ? `Через ${days} дня` : dateLabel(event.due_at);
}
function eventLabel(event: FinanceEvent) { return event.status==='not_started' ? 'Ожидает запуска' : event.blocked ? 'Приостановлено' : event.conditional ? (event.direction === 'outgoing' ? 'Оплата после подтверждения' : 'Поступит после подтверждения') : event.direction === 'incoming' ? 'Поступление' : event.reserved_minor >= event.amount_minor ? 'Из резерва' : 'Списание'; }

export function FinanceSummary({ overview }: { overview: FinanceOverview }) {

  return <section className="wallet-summary" aria-label="Краткая сводка финансов"><div className="wallet-available"><span>Доступно для оплаты</span><strong>{overview.available_minor===null?'—':money(overview.available_minor)}</strong></div><div className="wallet-reserved"><LockKeyhole size={17}/><span>В резерве</span><strong>{money(overview.reserved_minor)}</strong></div><div className="wallet-actions"><a className="button secondary" href="#/profile" onClick={()=>{sessionStorage.setItem('profile-return',window.location.hash);sessionStorage.setItem('profile-action','topup');}}>Пополнить</a><button className="text-button" onClick={()=>{const section=document.getElementById('finance-details');section?.scrollIntoView({behavior:'smooth',block:'start'});section?.focus({preventScroll:true});}}>Подробнее<ChevronDown size={16}/></button></div></section>;
}

export function Finance({ overview, onOpen, deals }: { overview: FinanceOverview; deals: Deal[]; onOpen: (deal: Deal) => void }) {
  const [historyFilter, setHistoryFilter] = useState('all');
  const plan = fundingPlan(overview.events, overview.available_minor, overview.as_of);

  const entries = overview.entries.filter(e => historyFilter === 'all' || historyFilter === 'reserve' && e.reserved_delta !== 0 || historyFilter === 'in' && e.available_delta > 0 || historyFilter === 'out' && e.available_delta < 0);
  const open = (id: string) => { const deal = deals.find(d => d.deal_id === id); if (deal) onOpen(deal); };
  return <section id="finance-details" tabIndex={-1} className="finance-section" aria-labelledby="finance-title"><div className="finance-heading"><h2 id="finance-title">Финансы</h2></div><div className="panel finance-disclosure">
    <div className="finance-panel"><div className="finance-metrics"><div className="finance-available"><span><Wallet size={17} />Доступно</span><strong>{overview.available_minor === null ? '—' : money(overview.available_minor)}</strong></div><div><span><LockKeyhole size={16} />В резерве</span><strong>{money(overview.reserved_minor)}</strong></div><div><span><ArrowDownLeft size={17} />Ожидаемые поступления</span><strong>{money(overview.incoming_reserved_minor)}</strong>{overview.incoming_reserved_minor>0&&<small>Пока недоступно для оплаты</small>}</div></div>
      {plan.required_minor>0&&plan.shortfall_minor!==0&&<div className="finance-plan"><CalendarDays size={18}/><div><strong>{plan.shortfall_minor===null?`На платежи в ближайшие 7 дней нужно ${money(plan.required_minor)}`:`Пополните кошелёк на ${money(plan.shortfall_minor)}`}</strong><p>{plan.shortfall_minor===null?'Текущий остаток неизвестен.':'Для платежей в ближайшие 7 дней.'}</p><a className="button secondary" href="#/profile" onClick={()=>{sessionStorage.setItem('profile-return',window.location.hash);sessionStorage.setItem('profile-action','topup');}}>Пополнить кошелёк</a></div></div>}
      <details className="finance-explainer"><summary><Info size={14}/>Что означают суммы<ChevronDown size={14}/></summary><p><strong>Доступно</strong> — общий кошелёк, из которого могут платить все ваши сделки.</p><p><strong>В резерве</strong> — деньги, закреплённые за конкретными сделками. Другие договоры их не расходуют. Залог не используется для оплаты аренды.</p><p><strong>Ожидаемые поступления</strong> — оплата, которую вы получите после выполнения условий. До этого потратить её нельзя.</p></details>
    </div>
    {!!overview.reserves?.length&&<section className="panel finance-reserves"><h3>Резервы по сделкам</h3><div className="table-scroll"><table><thead><tr><th>Договор</th><th>Назначение</th><th>Сумма</th></tr></thead><tbody>{overview.reserves.filter(r=>r.amount_minor>0).map(r=><tr key={`${r.deal_id}:${r.reserve_id}`}><td><button className="table-link" onClick={()=>open(r.deal_id)}>{deals.find(d=>d.deal_id===r.deal_id)?.title||'Договор'}</button></td><td>{{deposit:'Обеспечительный залог',payment:'Резерв оплаты',advance:'Аванс на аренду'}[r.kind]}</td><td>{money(r.amount_minor)}</td></tr>)}</tbody></table></div></section>}
    <details className="panel finance-history"><summary><span><History size={17} />История операций<span className="direction-count">{overview.entries.length}</span></span><ChevronDown size={17} /></summary><div className="finance-history-body"><div className="filter-tabs" role="group" aria-label="Тип операций">{[['all', 'Все'], ['in', 'Зачисления'], ['out', 'Списания'], ['reserve', 'Резервы']].map(([value, label]) => <button key={value} aria-pressed={historyFilter === value} className={historyFilter === value ? 'selected' : ''} onClick={() => setHistoryFilter(value)}>{label}</button>)}</div><div className="table-scroll"><table><thead><tr><th>Дата и операция</th><th>Изменение кошелька</th><th>Изменение резерва</th></tr></thead><tbody>{entries.map(e => <tr key={e.id}><td><button className="table-link" onClick={() => e.deal_id && open(e.deal_id)}>{e.title}</button><small className="block muted">{dateLabel(e.date)} · {e.detail}</small></td><td>{e.available_delta ? `${e.available_delta > 0 ? '+' : '−'}${money(Math.abs(e.available_delta))}` : '—'}</td><td>{e.reserved_delta ? `${e.reserved_delta > 0 ? '+' : '−'}${money(Math.abs(e.reserved_delta))}` : '—'}</td></tr>)}</tbody></table></div>{entries.length === 0 && <p className="empty-inline">Операций пока нет</p>}</div></details></div>

  </section>;
}

export function ActivePayments({ overview, deals, onOpen }: { overview: FinanceOverview; deals: Deal[]; onOpen: (deal: Deal) => void }) {
  const [direction, setDirection] = useState('all');
  const [expanded, setExpanded] = useState(false);
  const active = deals.filter(d => d.approvals.length === 2 && ['active', 'disputed'].includes(d.status));
  const rows = active.map(deal => ({ deal, event: overview.events.find(e => e.deal_id === deal.deal_id) })).filter(row => direction === 'all' || row.event?.direction === direction)
    .sort((a, b) => Number(a.event?.blocked || false) - Number(b.event?.blocked || false) || (a.event?.due_at ? Date.parse(a.event.due_at) : Infinity) - (b.event?.due_at ? Date.parse(b.event.due_at) : Infinity));
  return <section className="active-payments"><div className="deals-title"><div><h2>Активные договоры</h2></div><div className="filter-tabs" role="group" aria-label="Направление платежа">{[['all', 'Все'], ['outgoing', 'Я плачу'], ['incoming', 'Мне поступит']].map(([value, label]) => <button key={value} className={direction === value ? 'selected' : ''} aria-pressed={direction === value} onClick={() => setDirection(value)}>{label}</button>)}</div></div><div className="panel upcoming-list">{(expanded ? rows : rows.slice(0, 5)).map(({ deal, event }) => <button className="upcoming-deal" key={deal.deal_id} onClick={() => onOpen(deal)}><span className={`payment-direction ${event?.direction || ''}`}>{event?.direction === 'incoming' ? <ArrowDownLeft size={20} /> : <ArrowUpRight size={20} />}</span><span className="upcoming-name"><strong>{deal.title}</strong><Badge status={deal.status} /></span><span className="upcoming-date"><strong>{event ? relativeDate(event, overview.as_of) : 'По условиям договора'}</strong></span><span className="upcoming-amount"><strong>{event ? money(event.amount_minor) : '—'}</strong><small>{event ? eventLabel(event) : 'Нет плановой выплаты'}</small>{event && event.reserved_minor > 0 && <small className="reserved-hint">В резерве {money(event.reserved_minor)}</small>}</span><ArrowUpRight size={16} /></button>)}{rows.length === 0 && <div className="empty-inline"><CalendarDays size={26} /><strong>Активных договоров пока нет</strong></div>}</div>{rows.length > 5 && <Button variant="ghost" onClick={() => setExpanded(!expanded)}>{expanded ? 'Свернуть' : `Показать ещё ${rows.length - 5}`}</Button>}</section>;
}
