import { projectFinance } from './finance';
import { normalizeLogin, validLogin } from '../session';
import type { Approval, Deal, PaymentApi, Role, Scenario, Template } from './types';
import { contracts, descriptions, oneOffScenarios, questions, rentalScenarios } from '../data/fixtures';

export const STORAGE_KEY = 'programmable-payments-ui-v1';
export class ApiError extends Error { constructor(public code: string, message: string) { super(message); } }
export interface StorageLike { getItem(key: string): string | null; setItem(key: string, value: string): void }
const clone = <T,>(value: T): T => structuredClone(value);
const now = () => new Date().toISOString();
const stable = (value: unknown): unknown => Array.isArray(value) ? value.map(stable) : value && typeof value === 'object' ? Object.fromEntries(Object.entries(value).sort(([a], [b]) => a.localeCompare(b, 'en')).map(([k, v]) => [k, stable(v)])) : value;
const hash = async (value: unknown) => [...new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(JSON.stringify(stable(value)))))].map(v => v.toString(16).padStart(2, '0')).join('');
const approval = (role: Role, deal: Deal): Approval => ({ party_id: `${role}-001`, version: deal.version, dsl_sha256: deal.verification!.dsl_sha256, approved_at: now() });
function baseDeal(id: string, template: Template, title: string, status: Deal['status']): Deal {
  const generated = !['draft', 'interviewing'].includes(status);
  const contract = generated ? { ...clone(contracts[template]), contract_id: id } : null;
  const deal: Deal = { deal_id: id, session_id: `session-${id}`, title, template, status, version: 1, description: descriptions[template], amount_minor: contracts[template].payments[0].amount_minor, updated_at: '2026-11-30T12:00:00Z', messages: [], interview_step: generated ? 4 : 0, contract, verification: generated ? { valid: true, contract_id: id, version: 1, dsl_sha256: '0'.repeat(64), errors: [], warnings: [] } : null, issues: [], approvals: [], scenario: status === 'disputed' ? 'dispute' : 'success', simulation_step: status === 'disputed' ? 2 : status === 'completed' ? 2 : 1 };
  if (generated) deal.approvals = [approval('payee', deal)];
  if (['active', 'disputed', 'completed'].includes(status)) deal.approvals.push(approval('payer', deal));
  return deal;
}
const initialDeals = () => [baseDeal('rental-draft', 'rental', 'Аренда квартиры', 'draft'), baseDeal('sale-pending', 'sale', 'Продажа ноутбука', 'awaiting_approval'), baseDeal('rental-active', 'rental', 'Аренда студии', 'active'), baseDeal('service-complete', 'service', 'Разработка сайта', 'completed'), baseDeal('rental-dispute', 'rental', 'Аренда · спор о залоге', 'disputed')];

/** Isolated fixture adapter. It does not implement a verifier, AI, or payment engine. */
export function createMockApi(storage?: StorageLike, delayMs = 120): PaymentApi {
  let deals = initialDeals();
  try { const raw = storage?.getItem(STORAGE_KEY); if (raw) { const saved = JSON.parse(raw); if (saved.schema === 1 && Array.isArray(saved.deals) && saved.deals.every((d: Deal) => typeof d?.deal_id === 'string' && ['rental', 'sale', 'service'].includes(d.template) && Array.isArray(d.messages) && Array.isArray(d.approvals) && Array.isArray(d.issues) && Number.isInteger(d.interview_step) && d.interview_step >= 0 && d.interview_step <= 4)) deals = saved.deals; } } catch { /* A broken browser cache must not prevent opening the prototype. */ }
  const wait = () => new Promise<void>(resolve => setTimeout(resolve, delayMs));
  const get = (id: string) => { const deal = deals.find(d => d.deal_id === id); if (!deal) throw new ApiError('NOT_FOUND', 'Сделка не найдена. Вернитесь к списку сделок.'); return deal; };
  const persist = (d: Deal) => { d.updated_at = now(); try { storage?.setItem(STORAGE_KEY, JSON.stringify({ schema: 1, deals })); } catch { /* Memory-only mode when browser storage is full/disabled. */ } return clone(d); };
  const frames = (d: Deal) => d.template === 'rental' ? rentalScenarios[d.scenario] : oneOffScenarios(d.template)[d.scenario];
  return {
    async finance(login) { await wait(); const snapshots = new Map(deals.filter(d => d.contract && d.approvals.length === 2 && d.status !== 'ready').map(d => [d.deal_id, clone(frames(d)[Math.min(d.simulation_step, frames(d).length - 1)])])); return projectFinance(clone(deals), snapshots, login, now()); },
    async listDeals() { await wait(); return clone(deals); },
    async getDeal(id) { await wait(); return clone(get(id)); },
    async createDeal(template, description, creatorLogin, _creatorRole, title) {
      await wait(); if (!description.trim()) throw new ApiError('EMPTY_DESCRIPTION', 'Опишите условия сделки.');
      const id = crypto.randomUUID(); const d = baseDeal(id, template, title?.trim() || contracts[template].title, 'interviewing');
      d.creator_login = creatorLogin ? normalizeLogin(creatorLogin) : undefined;
      d.description = description.trim(); d.simulation_step = 0; d.messages = [{ role: 'user', content: d.description }, { role: 'assistant', content: questions(template)[0][0] }];
      deals.unshift(d); return persist(d);
    },
    async message(id, text) {
      await wait(); const d = get(id); if (!text.trim()) throw new ApiError('EMPTY_MESSAGE', 'Введите ответ.');
      if (d.interview_step >= 4) return clone(d);
      d.messages.push({ role: 'user', content: text.trim() }); d.interview_step++;
      d.messages.push({ role: 'assistant', content: d.interview_step < 4 ? questions(d.template)[d.interview_step][0] : 'Все условия демонстрационного примера собраны. Можно посмотреть договор. В рабочей версии ответы обработает AI-модуль.' });
      d.status = 'interviewing'; return persist(d);
    },
    async answerFields(id, answers, expectedVersion) {
      await wait(); const d = get(id);
      if (d.version !== expectedVersion) throw new ApiError('VERSION_CONFLICT', 'Версия сделки изменилась. Обновите страницу.');
      if (d.interview_step >= 4) return clone(d);
      if (!answers.length || answers.some((a, i) => a.index !== d.interview_step + i || a.index > 3 || !a.text.trim() || a.text.length > 1000))
        throw new ApiError('INVALID_ANSWERS', 'Заполните условия по порядку, без пропусков.');
      d.messages.push({ role: 'user', content: answers.map(a => `${questions(d.template)[a.index][0]}\n${a.text.trim()}`).join('\n\n') });
      d.interview_step += answers.length;
      d.messages.push({ role: 'assistant', content: d.interview_step < 4 ? questions(d.template)[d.interview_step][0] : 'Все условия демонстрационного примера собраны. Можно посмотреть договор. В рабочей версии ответы обработает AI-модуль.' });
      d.status = 'interviewing'; return persist(d);
    },
    async generate(id, expectedVersion) {
      await wait(); const d = get(id);
      if (d.version !== expectedVersion) throw new ApiError('VERSION_CONFLICT', 'Версия сделки изменилась. Обновите страницу.');
      if (d.interview_step < 4) throw new ApiError('INCOMPLETE', 'Сначала уточните все условия.');
      if (d.verification?.valid) return clone(d);
      d.contract = { ...clone(contracts[d.template]), contract_id: d.deal_id, version: d.version };
      d.verification = { valid: true, contract_id: id, version: d.version, dsl_sha256: await hash(d.contract), errors: [], warnings: [] };
      d.issues = [{ issue_id: 'timeout', severity: 'warning', message: 'Риск бессрочного удержания средств при споре', status: 'resolved', resolution: 'В примере установлен срок 7 дней и возврат оставшихся резервов плательщику.' }, { issue_id: 'penalty-cap', severity: 'warning', message: d.template === 'rental' ? 'Неограниченная пеня за просрочку' : 'Оплата без подтверждения результата', status: 'resolved', resolution: d.template === 'rental' ? 'В примере пеня ограничена 2 500 ₽ на один платёж.' : 'Выплата разрешена только после подтверждения плательщиком; предусмотрен возврат по сроку.' }];
      d.status = 'verified'; return persist(d);
    },
    async sendDeal(id, senderLogin, recipientLogin, expectedVersion) {
      await wait(); const d = get(id);
      const sender = normalizeLogin(senderLogin), recipient = normalizeLogin(recipientLogin);
      if (!validLogin(sender)) throw new ApiError('LOGIN_REQUIRED', 'Войдите в аккаунт перед отправкой.');
      if (d.creator_login && d.creator_login !== sender) throw new ApiError('WRONG_ACCOUNT', 'Отправить договор может только его создатель.');
      if (!validLogin(recipient)) throw new ApiError('INVALID_LOGIN', 'Введите логин второй стороны: от 3 до 32 символов.');
      if (sender === recipient) throw new ApiError('SELF_INVITATION', 'Укажите логин другого участника.');
      if (d.version !== expectedVersion) throw new ApiError('VERSION_CONFLICT', 'Версия сделки изменилась. Обновите страницу.');
      if (!d.contract || !d.verification?.valid) throw new ApiError('NOT_VERIFIED', 'Сначала получите проверенный договор.');
      if (d.sender_login === sender && d.recipient_login === recipient && d.approvals.length) return clone(d);
      if (d.approvals.length || d.sender_login) throw new ApiError('ALREADY_SENT', 'Договор уже отправлен. Для смены участника уточните условия заново.');
      const boundHash = await hash({ contract: d.contract, sender_login: sender, recipient_login: recipient });
      d.sender_login = sender; d.recipient_login = recipient;
      d.verification.dsl_sha256 = boundHash;
      d.approvals = [approval('payee', d)]; d.status = 'awaiting_approval';
      return persist(d);
    },
    async approve(id, role, version, actorLogin) {
      await wait(); const d = get(id);
      if (d.version !== version) throw new ApiError('VERSION_CONFLICT', 'Подтверждение относится к устаревшей версии.');
      if (!d.verification?.valid || !d.contract) throw new ApiError('NOT_VERIFIED', 'Сначала получите проверенный договор.');
      if (d.sender_login && normalizeLogin(actorLogin || '') !== (role === 'payee' ? d.sender_login : d.recipient_login)) throw new ApiError('WRONG_ACCOUNT', 'Войдите под логином участника этого договора.');
      if (d.approvals.some(a => a.party_id === `${role}-001`)) return clone(d);
      d.approvals.push(approval(role, d));
      d.status = d.approvals.length === 2 ? 'ready' : 'awaiting_approval'; return persist(d);
    },
    async revise(id) {
      await wait(); const d = get(id); if (['active', 'disputed', 'completed', 'cancelled'].includes(d.status)) throw new ApiError('ALREADY_STARTED', 'Начавшийся контракт нельзя изменить. Создайте новую сделку.');
      d.version++; d.contract = null; d.verification = null; d.approvals = []; d.issues = []; d.status = 'interviewing'; d.interview_step = 0;
      d.sender_login = undefined; d.recipient_login = undefined;
      d.messages = [{ role: 'user', content: d.description }, { role: 'assistant', content: questions(d.template)[0][0] }]; return persist(d);
    },
    async start(id, scenario) {
      await wait(); const d = get(id);
      if (!d.verification?.valid || d.approvals.length !== 2) throw new ApiError('APPROVALS_REQUIRED', 'Нужны проверка договора и согласие обеих сторон.');
      if (d.template !== 'rental' && scenario === 'late') throw new ApiError('EVENT_NOT_ALLOWED', 'Просрочка показывается на регулярном платеже аренды.');
      d.scenario = scenario; d.simulation_step = 0; d.status = 'active'; return persist(d);
    },
    async step(id) { await wait(); const d = get(id); if (!d.verification?.valid || d.approvals.length !== 2) throw new ApiError('APPROVALS_REQUIRED', 'Сначала подтвердите контракт.'); d.simulation_step = Math.min(d.simulation_step + 1, frames(d).length - 1); d.status = frames(d)[d.simulation_step].status; return persist(d); },
    async snapshot(deal) { return clone(frames(deal)[Math.min(deal.simulation_step, frames(deal).length - 1)]); },
  };
}

const safeStorage = (): StorageLike | undefined => { try { return window.localStorage; } catch { return undefined; } };
export const api = createMockApi(typeof window === 'undefined' ? undefined : safeStorage());
