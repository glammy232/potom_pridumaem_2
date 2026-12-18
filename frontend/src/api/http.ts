import type { Deal, PaymentApi, Contract, Snapshot, Status } from './types';
import { generationStart, generationError } from './generation';
import type { FinanceOverview } from './finance';
type Raw = Record<string, any>;
export async function request(path: string, body?: unknown, signal?:AbortSignal): Promise<any> {
  const response = await fetch('/api/v1' + path, { method: body === undefined ? 'GET' : 'POST', credentials: 'include', signal, headers: body === undefined ? {} : { 'Content-Type': 'application/json', 'Idempotency-Key': crypto.randomUUID() }, ...(body === undefined ? {} : { body: JSON.stringify(body) }) });
  const value = await response.json();
  if (!response.ok) throw new Error(value.error?.message || value.detail?.[0]?.msg || `Ошибка сервера ${response.status}`);
  return value.data;
}
export function mapFinanceEntry(e:Raw){return {id:e.id,deal_id:e.deal_id,title:({freeze:'Резервирование',release:'Выплата',refund:'Возврат',penalty:'Пеня',allocate:'Оплата из аванса',top_up:'Пополнение'} as Record<string,string>)[e.type]||e.type,date:e.virtual_time,available_delta:e.available_delta,reserved_delta:e.reserved_delta,detail:e.deal_title||(e.deal_id?'Договор':'Пополнение')};}
let currentUser: Raw | null = null;
export const auth = { me: async () => { currentUser = await request('/me'); return currentUser; }, login: async (login: string, password: string, register: boolean, fullName?:string) => { const user: Raw = await request('/auth/' + (register ? 'register' : 'login'), { login, password, ...(register&&fullName?{full_name:fullName}:{}) }); currentUser = user; return user; }, logout: () => request('/auth/logout', {}), topup: (amount_minor: number) => request('/wallet/topups', { amount_minor }) };
export function mapDeal(d: Raw): Deal {
 const c=d.contract, t=c?.dsl.terms || d.terms || {}, start=c?.execution_context.initial_time || '2026-12-01T00:00:00Z';
 const deadline=t.confirmation_deadline_at || t.acceptance_deadline_at || t.handover_deadline_at || start;
 const contract: Contract | null=c ? { schema_version:'0.2.0', contract_id:d.deal_id, version:d.version, template:d.template, title:t.subject, subject:t.subject, currency:'RUB', parties:c.parties.map((p: Raw)=>({...p,display_name:d.approvals?.find((a:Raw)=>a.party_id===p.party_id)?.full_name || d.profile_names?.[p.party_id] || p.login})), term:{starts_at:t.starts_at||start,ends_at:t.ends_at_exclusive||deadline}, fulfillment:{event_type:{sale:'delivery_confirmed',service:'service_accepted',rental:'apartment_handover_confirmed'}[d.template as 'sale'],deadline_at:deadline},payments:c.payments,deposit_minor:t.deposit_minor||0,late_policy:{grace_days:3,daily_bps:10,cap_minor:Math.floor((t.monthly_amount_minor||0)/10),default_after_days:14},dispute_policy:{resolution_days:7,fallback:'refund_payer'},cancellation_policy:'mutual_before_fulfillment'} : null;
 return {...d,server:{...d,interview_error:(typeof sessionStorage !== 'undefined' ? sessionStorage.getItem('interview-error:'+d.deal_id) : null),viewer_party_id:currentUser?.user_id,viewer_role:c?.parties.find((p:Raw)=>p.party_id===currentUser?.user_id)?.role || (d.creator_id===currentUser?.user_id?(d.creator_role||'payee'):(d.creator_role==='payer'?'payee':'payer'))},sender_login:d.sent_at?d.creator_login:undefined,amount_minor:t.amount_minor||t.monthly_amount_minor||0,contract,issues:d.critique?.issues||[],interview_step:d.ready_for_generation?4:0,scenario:'success',simulation_step:0} as unknown as Deal;
}
async function get(id: string) {const d=await request('/deals/'+id);if(d.recipient_id===currentUser?.user_id&&d.sent_at&&!d.read_at){const read=await request(`/deals/${id}/read`,{});d.read_at=read.read_at;}return mapDeal(d);}
async function signBody(id: string, version?: number) {const d=await get(id);if(version!==undefined&&d.version!==version)throw new Error('Версия договора изменилась. Откройте её заново и проверьте условия.');return {expected_version:d.version,dsl_sha256:d.verification!.dsl_sha256};}
export const api: PaymentApi = {
 async listDeals(){ const items:Deal[]=[];let cursor=''; do {const page=await request('/deals?limit=100'+(cursor?'&cursor='+encodeURIComponent(cursor):''));items.push(...page.items.map(mapDeal));cursor=page.next_cursor;}while(cursor);return items; },
 getDeal:get,
 async createDeal(template,description,_creator,creatorRole='payee',title=''){ const d=await request('/deals',{template,description,timezone:'UTC',creator_role:creatorRole,title:title.trim()});return get(d.deal_id); },
 async message(id,text){const d=await get(id);await request(`/deals/${id}/messages`,{message_id:crypto.randomUUID(),text,expected_version:d.version});typeof sessionStorage !== 'undefined' && sessionStorage.removeItem('interview-error:'+id);return get(id);},
 async answerFields(id,answers){return this.message(id,answers.map(a=>a.text).join('\n'));},
 async generate(id,version,recipientLogin,confirmation){const [ctx,deal]=await Promise.all([request('/context'),get(id)]);const result=await request(`/deals/${id}/prepare`,{expected_version:version,recipient_login:recipientLogin,confirmed_amounts:confirmation?.amounts,property_address:confirmation?.property_address,accept_escrow:confirmation?.accept_escrow||false,initial_time:generationStart(deal,ctx.virtual_time),mode:'multi_agent'});if(result.status!=='verified')throw new Error(generationError(result));return get(id);},
 async sendDeal(id,_sender,recipient,version){const d=await get(id);if(recipient!==d.recipient_login)throw new Error('Получатель изменился. Вернитесь к уточнению и сформируйте новую версию.');await request(`/deals/${id}/send`,await signBody(id,version));return get(id);},
 async approve(id,_role,version){await request(`/deals/${id}/accept`,await signBody(id,version));return get(id);},
 async revise(id){const d=await get(id);await request(`/deals/${id}/revise`,{expected_version:d.version,description:d.description});return get(id);},
 async start(id){await request(`/deals/${id}/simulations`,await signBody(id));return get(id);},
 async step(){throw new Error('Выберите событие исполнения.');},
 async snapshot(d):Promise<Snapshot>{const run=await request('/simulations/'+d.server!.simulation_id),s=run.state;return {status:s.lifecycle as Status,title:'Состояние договора',note:'Данные сервера',date:s.virtual_time,payer:d.server?.viewer_role==='payer'?(s.wallets[0]?.available_minor||0):0,payee:d.server?.viewer_role==='payee'?(s.wallets[0]?.available_minor||0):0,escrow:s.reserves.reduce((a:number,v:Raw)=>a+v.amount_minor,0),total:0,events:[],operations:[],next_label:null};},
 async finance():Promise<FinanceOverview>{const [f,l]=await Promise.all([request('/me/finance'),request('/me/ledger?limit=100')]);return {...f,ledger_cursor:l.next_cursor,entries:l.items.map(mapFinanceEntry),events:f.events.map((e:Raw)=>({...e,note:e.blocked?'Выплаты приостановлены: спор':e.status==='not_started'?'После второй подписи сумма перейдёт на виртуальный счёт сделки':e.conditional?'После подтверждения результата':'Автоматически по графику'}))};}
};
