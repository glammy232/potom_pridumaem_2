import type { Deal, Snapshot } from './types';

export interface FinanceEvent { id: string; deal_id: string; title: string; due_at: string | null; amount_minor: number; direction: 'incoming' | 'outgoing'; reserved_minor: number; conditional: boolean; blocked: boolean; status?: string; note: string }
export interface FinanceEntry { id: string; deal_id?: string; title: string; date: string; available_delta: number; reserved_delta: number; detail: string }
export interface FinanceReserve { deal_id: string; reserve_id: string; kind: 'payment' | 'deposit' | 'advance'; amount_minor: number }
export interface FinanceOverview { ledger_cursor?: string | null; reserves?: FinanceReserve[]; as_of: string; available_minor: number | null; reserved_minor: number; incoming_reserved_minor: number; entries: FinanceEntry[]; events: FinanceEvent[]; demo: boolean }
const isoDate = (date: string) => { const [day, month, year] = date.split('.'); return `${year}-${month}-${day}T00:00:00Z`; };
export const financeDay = (date: string) => Date.parse(date.slice(0, 10) + 'T00:00:00Z');
export const daysUntil = (date: string, asOf: string) => Math.round((financeDay(date) - financeDay(asOf)) / 86400000);

/** Fixture read model only. Emulator runs have separate wallets: never sum their wallet balances. */
export function projectFinance(deals: Deal[], snapshots: Map<string, Snapshot>, login: string, asOf: string): FinanceOverview {
  const events: FinanceEvent[] = [];
  let reserved = 0, incomingReserved = 0;
  const entries: FinanceEntry[] = [];
  for (const deal of deals) {
    if (!deal.contract || deal.approvals.length !== 2) continue;
    if (deal.sender_login && login !== deal.sender_login && login !== deal.recipient_login) continue;
    // Unbound fixtures show the payer's perspective; signed contracts use their bound participant.
    const payer = deal.sender_login ? deal.recipient_login === login : true;
    const snapshot = snapshots.get(deal.deal_id);
    if (snapshot) {
      if (payer) reserved += snapshot.escrow; else incomingReserved += Math.max(0, snapshot.escrow - deal.contract.deposit_minor);
      for (const op of snapshot.operations) {
        let availableDelta = 0, reservedDelta = 0;
        if (op.type === 'freeze' && payer) { availableDelta = -op.amount_minor; reservedDelta = op.amount_minor; }
        if (op.type === 'release') { if (payer) reservedDelta = -op.amount_minor; else availableDelta = op.amount_minor; }
        if (op.type === 'refund' && payer) { availableDelta = op.amount_minor; reservedDelta = -op.amount_minor; }
        if (op.type === 'top_up' && payer) availableDelta = op.amount_minor;
        if (op.type === 'penalty') availableDelta = payer ? -op.amount_minor : op.amount_minor;
        if (availableDelta || reservedDelta) entries.push({ id: `${deal.deal_id}:${deal.scenario}:${op.id}`, deal_id: deal.deal_id, title: op.label, date: isoDate(op.date), available_delta: availableDelta, reserved_delta: reservedDelta, detail: deal.title });
      }
    }
    if (!['active', 'ready', 'disputed'].includes(deal.status)) continue;
    const c = deal.contract;
    const released = snapshot?.operations.filter(o => o.type === 'release').reduce((n, o) => n + o.amount_minor, 0) || 0;
    let alreadyPaid = released;
    const depositReserve = Math.min(snapshot?.escrow || 0, c.deposit_minor);
    let paymentReserve = Math.max(0, (snapshot?.escrow || 0) - depositReserve);
    for (const payment of c.payments) {
      const paid = Math.min(alreadyPaid, payment.amount_minor); alreadyPaid -= paid;
      if (paid === payment.amount_minor) continue;
      const amount = payment.amount_minor - paid + (deal.status === 'ready' && payment === c.payments[0] ? c.deposit_minor : 0);
      const covered = Math.min(paymentReserve, amount); paymentReserve -= covered;
      const conditional = deal.template !== 'rental' || (deal.status !== 'ready' && released === 0 && payment === c.payments[0]);
      events.push({ id: `${deal.deal_id}:${payment.payment_id}`, deal_id: deal.deal_id, title: deal.title,
        due_at: conditional ? c.fulfillment.deadline_at : payment.due_at, amount_minor: amount,
        direction: payer ? 'outgoing' : 'incoming', reserved_minor: covered, conditional,
        blocked: deal.status === 'disputed', note: deal.status === 'disputed' ? 'Выплаты приостановлены: открыт спор' : conditional ? 'После подтверждения результата; дата — крайний срок подтверждения, не обещание выплаты' : deal.status === 'ready' ? 'При запуске: первый платёж и залог (если предусмотрен). Резерв ещё не создан' : 'По графику договора' });
    }
  }
  // Independent simulator snapshots do not provide a shared account ledger or spendable balance.
  // null deliberately means unknown, never zero and never a sum of per-run seeded wallets.
  return { as_of: asOf, available_minor: null, reserved_minor: reserved, incoming_reserved_minor: incomingReserved,
    entries: entries.sort((a, b) => Date.parse(b.date) - Date.parse(a.date) || a.id.localeCompare(b.id)),
    events: events.sort((a, b) => Number(a.blocked) - Number(b.blocked) || (a.due_at ? Date.parse(a.due_at) : Infinity) - (b.due_at ? Date.parse(b.due_at) : Infinity) || a.id.localeCompare(b.id)), demo: true };
}

/** Reserve belongs to one obligation. Expected income never covers future expenses in this estimate. */
export function fundingPlan(events: FinanceEvent[], available: number | null, asOf: string, horizon = 7) {
  const required = events.filter(e => e.direction === 'outgoing' && !e.blocked && e.due_at && daysUntil(e.due_at, asOf) <= horizon)
    .reduce((n, e) => n + Math.max(0, e.amount_minor - e.reserved_minor), 0);
  return { required_minor: required, shortfall_minor: available === null ? null : Math.max(0, required - available) };
}
