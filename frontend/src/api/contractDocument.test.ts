import test from 'node:test';
import { pageFor, executionRedirect } from './navigation';
import assert from 'node:assert/strict';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { ContractDocument } from '../components/ContractDocument';
import { WaitingPage, PartyPage } from '../pages/Live';
import { createMockApi } from './mock';

async function rental() {
  const deal = await createMockApi(undefined, 0).getDeal('rental-active');
  deal.creator_login='landlord'; deal.recipient_login='tenant';
  deal.server={creator_id:'payee-001',recipient_id:'payer-001',viewer_party_id:'payee-001',sent_at:'2026-12-01T10:00:00Z',profile_names:{'payer-001':'Тестовый Арендатор','payee-001':'Тестовый Арендодатель'},contract:{parties:[{party_id:'payer-001',login:'tenant',role:'payer'},{party_id:'payee-001',login:'landlord',role:'payee'}],dsl:{terms:{payment_day:7,late_policy_preset:'standard'}},property_address:'Учебный адрес'}};
  return deal;
}
const actions={busy:false,onOpen:()=>{},onCopy:()=>{},onParty:()=>{}};

test('contract includes the agreed finances, signatures and all rental obligations with closed details',async()=>{
 const deal=await rental();
 const html=renderToStaticMarkup(createElement(ContractDocument,{deal}));
 for(const text of ['Тестовый Арендатор','Тестовый Арендодатель','Учебный адрес','7-го числа','При второй подписи на виртуальный счёт сделки','График платежей','Выплата и возврат','Просрочка и спор','14 дней','7 дней']) assert.ok(html.includes(text),text);
 assert.equal((html.match(/class="signature-state signed"/g)||[]).length,2);
 assert.equal((html.match(/<details/g)||[]).length,3);
 assert.ok(!/<details[^>]*\bopen\b/.test(html));
 assert.ok(!html.includes('кошельке:')&&!html.includes('Доступно на кошельке'));
});
test('a previous-version approval is never shown as a signature on the current document',async()=>{
 const deal=await rental();deal.version=2;
 const html=renderToStaticMarkup(createElement(ContractDocument,{deal}));
 assert.equal((html.match(/class="signature-state signed"/g)||[]).length,0);
 assert.equal((html.match(/Ожидает подписи/g)||[]).length,2);
});
test('sent contract waits for recipient without offering the sender a recipient signing action',async()=>{
 const deal=await rental();deal.approvals=deal.approvals.filter(a=>a.party_id==='payee-001');
 const html=renderToStaticMarkup(createElement(WaitingPage,{deal,...actions}));
 assert.ok(html.includes('Договор отправлен')&&html.includes('Скопировать ссылку'));
 assert.ok(!html.includes('Запустить и зарезервировать')&&!html.includes('Проверить и подписать')&&!html.includes('Открыть страницу получателя'));
});
for (const template of ['rental','sale','service'] as const) for (const role of ['payer','payee'] as const) {
 test(`${template}/${role}: second signature opens execution without another reserve action`,async()=>{
  const deal=await rental();deal.template=template;deal.server!.viewer_role=role;deal.server!.simulation_id='already-started';
  for(const status of ['active','disputed','completed','cancelled','defaulted'] as const) {
   deal.status=status;
   const html=renderToStaticMarkup(createElement(WaitingPage,{deal,...actions}));
   assert.ok(html.includes('К сделке'));
   assert.ok(!html.includes('Зарезервировать')&&!html.includes('Проверить и подписать'));
   assert.equal(pageFor(deal),'emulator');
   for(const page of ['waiting','party','contract']) assert.ok(executionRedirect(deal,page));
   assert.ok(!executionRedirect(deal,'emulator'));
  }
 });
}
test('legacy two-signature records require recipient confirmation rather than a separate payer launch',async()=>{
 const deal=await rental();delete deal.server!.simulation_id;deal.status='ready';
 const html=renderToStaticMarkup(createElement(WaitingPage,{deal,...actions}));
 assert.ok(!html.includes('Зарезервировать'));
 deal.server!.viewer_party_id=deal.server!.recipient_id;
 assert.ok(renderToStaticMarkup(createElement(WaitingPage,{deal,...actions})).includes('Завершить подписание'));
 const party=renderToStaticMarkup(createElement(PartyPage,{deal,login:'tenant',busy:false,onLogin:()=>{},onConfirm:()=>{}}));
 assert.ok(party.includes('Подписать и начать')&&!party.includes('Подпись сохранена'));
 assert.ok(!executionRedirect(deal,'waiting'));
});
test('a signed incoming contract offers opening it instead of signing a second time',async()=>{
 const deal=await rental();deal.server!.simulation_id='started';
 const html=renderToStaticMarkup(createElement(PartyPage,{deal,login:'tenant',busy:false,onLogin:()=>{},onConfirm:()=>{}}));
 assert.ok(html.includes('Подпись сохранена')&&html.includes('К договору'));
 assert.ok(!html.includes('Я проверил условия и подписываю'));
});
test('recipient sees a compact sign-and-start action and immediate funding consequence',async()=>{
 const deal=await rental();deal.approvals=deal.approvals.filter(a=>a.party_id==='payee-001');deal.server!.viewer_role='payer';
 const html=renderToStaticMarkup(createElement(PartyPage,{deal,login:'tenant',busy:false,onLogin:()=>{},onConfirm:()=>{}}));
 assert.ok(html.includes('Подписать и начать'));
 assert.ok(html.includes('Сразу на виртуальный счёт сделки из вашего кошелька'));
 assert.ok(!html.includes('Подпись не списывает')&&!html.includes('эскроу'));
});

test('deadline tile shows exact local time before signature',async()=>{
 const deal=await rental();deal.template='sale';deal.approvals=[];deal.server!.timezone='Asia/Yekaterinburg';deal.contract!.fulfillment.deadline_at='2026-12-20T15:00:00Z';
 const html=renderToStaticMarkup(createElement(ContractDocument,{deal}));
 assert.match(html,/Принять результат до<\/small><strong>[^<]*20:00[^<]*Asia\/Yekaterinburg/);
});
test('rental editor keeps nonmidnight exclusive end in datetime input',async()=>{
 const {ReviewTermsEditor}=await import('../components/ReviewTermsEditor');
 const deal=await rental();deal.server!.timezone='UTC';deal.server!.terms={ends_at_exclusive:'2027-01-21T07:00:00Z'};
 const html=renderToStaticMarkup(createElement(ReviewTermsEditor,{deal,onSave:async()=>true,onDirty:()=>{}}));
 assert.match(html,/type="datetime-local"[^>]*value="2027-01-21T07:00:00"/);
});
