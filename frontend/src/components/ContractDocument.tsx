import { CalendarDays, Check, ChevronDown, Clock3, Coins, FileText, LockKeyhole } from 'lucide-react';
import type { Deal } from '../api/types';
import { fullDate, money } from './ui';

type Party = { party_id: string; login?: string; display_name?: string; role: string };
export const partyRole = (template: string, role: string) => template === 'rental' ? (role === 'payer' ? 'Арендатор' : 'Арендодатель') : template === 'sale' ? (role === 'payer' ? 'Покупатель' : 'Продавец') : (role === 'payer' ? 'Заказчик' : 'Исполнитель');
export const signatureDate = (value: string) => new Date(value).toLocaleString('ru-RU', { year:'numeric', day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit', timeZoneName: 'short' });

export function ContractDocument({ deal, compact = false }: { deal: Deal; compact?: boolean }) {
  const c = deal.contract!;
  const terms = deal.server?.contract?.dsl?.terms || deal.server?.terms || {};
  const zone=deal.server?.timezone || 'UTC';
  const rental = deal.template === 'rental';
  const total = c.payments.reduce((sum, p) => sum + p.amount_minor, 0);
  const startReserve = c.payments[0].amount_minor + c.deposit_minor;
  const parties: Party[] = deal.server?.contract?.parties || c.parties;
  const deadline = c.fulfillment.deadline_at;
  const dateTime=(value:string)=>new Date(value).toLocaleString('ru-RU',{timeZone:zone,year:'numeric',month:'long',day:'numeric',hour:'2-digit',minute:'2-digit'});
  const metrics = [
    { icon: Coins, label: rental ? 'В месяц' : 'Стоимость', value: money(c.payments[0].amount_minor) },
    { icon: LockKeyhole, label: rental ? 'Залог' : 'Резерв при запуске', value: money(rental ? c.deposit_minor : startReserve) },
    { icon: CalendarDays, label: rental ? 'Срок аренды' : 'Срок сделки', value: `${rental?dateTime(c.term.starts_at):fullDate(c.term.starts_at,zone)} — ${rental?dateTime(c.term.ends_at):fullDate(c.term.ends_at,zone)} (${zone})` },
    { icon: Clock3, label: rental ? 'День оплаты' : 'Принять результат до', value: rental ? `${terms.payment_day || 1}-го числа${terms.payment_day>28?' · в коротком месяце — в последний день':''}` : `${dateTime(deadline)} (${zone})` },
  ];
  return <article className={`panel contract-document ${compact ? 'compact' : ''}`} aria-label="Договор">
    <header className="contract-document-head"><span><FileText size={18} />Договор</span><span className="badge neutral">Версия {deal.version}</span></header>
    <h2>{deal.title || c.title}</h2>
    <div className="contract-object"><p className="contract-subject">{c.subject}</p>
    {rental&&deal.server?.contract?.property_address && <p className="contract-address">{deal.server.contract.property_address}</p>}</div>
    <div className="contract-signatories">{parties.map(p => {
      const signature = deal.approvals.find(a => a.party_id === p.party_id && a.version === deal.version);
      const name = signature?.full_name || deal.server?.profile_names?.[p.party_id] || p.display_name || p.login || partyRole(deal.template,p.role);
      return <section key={p.party_id} className="contract-signatory"><span className="contract-role">{partyRole(deal.template, p.role)}</span><strong>{name}</strong>{p.login&&<span className="muted">@{p.login}</span>}<span className={`signature-state ${signature ? 'signed' : ''}`}>{signature ? <><Check size={14} />Подписано</> : <><Clock3 size={14} />Ожидает подписи</>}</span>{signature?.approved_at && <time dateTime={signature.approved_at}>{signatureDate(signature.approved_at)} · реальное время</time>}</section>;
    })}</div>
    <div className="rules-grid">{metrics.map(({ icon: Icon, label, value }) => <div className="rule-tile" key={label}><Icon size={22} strokeWidth={1.6} /><div><small>{label}</small><strong>{value}</strong></div></div>)}</div>
    <div className="contract-reserve-line"><span>При второй подписи на виртуальный счёт сделки</span><strong>{money(startReserve)}</strong></div>
    {deal.template === 'service' && terms.acceptance_criteria?.length > 0 && <section className="contract-criteria"><h3>Что входит в результат</h3><ul>{terms.acceptance_criteria.map((criterion: string) => <li key={criterion}>{criterion}</li>)}</ul></section>}
    {rental && <details className="contract-details"><summary><span>График платежей <small>{c.payments.length} платежей · {money(total)}</small></span><ChevronDown size={17} /></summary><div className="table-scroll"><table><thead><tr><th>Дата</th><th>Оплата</th></tr></thead><tbody>{c.payments.map(p => <tr key={p.payment_id}><td>{fullDate(p.due_at,zone)}</td><td>{money(p.amount_minor)}</td></tr>)}</tbody></table></div></details>}
    <details className="contract-details"><summary><span>Выплата и возврат</span><ChevronDown size={17} /></summary><dl className="contract-conditions">
      <div><dt>Резервирование</dt><dd>{rental ? 'При второй подписи — первый месяц и залог. Следующие платежи списываются автоматически: сначала из аванса, затем из общего кошелька.' : 'При второй подписи полная стоимость переводится на виртуальный счёт сделки.'}</dd></div>
      <div><dt>{rental ? 'Ключи и заселение' : deal.template === 'sale' ? 'Получение товара' : 'Приёмка работы'}</dt><dd>{partyRole(deal.template, 'payer')} подтверждает {rental?'получение ключей и доступ в квартиру':'результат'} до {new Date(deadline).toLocaleString('ru-RU',{timeZone:zone,year:'numeric',month:'long',day:'numeric',hour:'2-digit',minute:'2-digit'})} ({zone}){rental?`, начиная с ${fullDate(c.term.starts_at,zone).replace(/\.$/,'')}, в том числе в этот же день`:''}. После подтверждения {money(c.payments[0].amount_minor)} получает {partyRole(deal.template, 'payee').toLowerCase()}.</dd></div>
      <div><dt>Если подтверждения нет</dt><dd>По истечении срока оставшийся резерв возвращается плательщику, договор прекращается.</dd></div>
      {rental && <><div><dt>Срок аренды</dt><dd>С {dateTime(c.term.starts_at)} до {dateTime(c.term.ends_at)} ({zone}).</dd></div><div><dt>Залог</dt><dd>{c.deposit_minor ? `${money(c.deposit_minor)} возвращается арендатору по окончании аренды, если нет спора. Не используется для оплаты аренды и пени.` : 'Отдельный залог не предусмотрен.'}</dd></div><div><dt>Аванс на будущие месяцы</dt><dd>Можно внести заранее и вернуть свободную часть в кошелёк. Другие сделки этот аванс не используют.</dd></div></>}
    </dl></details>
    <details className="contract-details"><summary><span>{rental ? 'Просрочка и спор' : 'Спор и прекращение'}</span><ChevronDown size={17} /></summary><dl className="contract-conditions">
      {rental && <><div><dt>Просрочка</dt><dd>{terms.late_policy_preset === 'none' ? 'Без пени.' : `Первые 3 дня без пени, затем 0,1% в день, максимум ${money(Math.floor(c.payments[0].amount_minor / 10))} за платёж.`} Пеня оплачивается из общего кошелька.</dd></div><div><dt>Неоплата</dt><dd>Через 14 дней просрочки договор прекращается. Оставшиеся резервы возвращаются арендатору.</dd></div></>}
      <div><dt>Открытие спора</dt><dd>Выплаты из оставшегося резерва приостанавливаются.{rental ? ' Свободный аванс возвращается арендатору.' : ''} Уже выплаченные деньги не отзываются.</dd></div>
      <div><dt>Решение</dt><dd>За 7 дней стороны могут вместе выбрать получателя оставшегося резерва. Без общего решения он возвращается плательщику, договор прекращается.</dd></div>
    </dl></details>
  </article>;
}
