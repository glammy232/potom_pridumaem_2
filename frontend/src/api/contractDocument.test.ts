import test from 'node:test';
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
const actions={busy:false,onEmulate:()=>{},onCopy:()=>{},onParty:()=>{}};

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
test('two current signatures unlock launching, while stale signatures do not',async()=>{
 const deal=await rental();deal.server!.viewer_role='payer';
 assert.ok(renderToStaticMarkup(createElement(WaitingPage,{deal,...actions})).match(/>Зарезервировать [^<]+ и запустить<\/button>/));
 deal.server!.viewer_role='payee';
 assert.ok(!renderToStaticMarkup(createElement(WaitingPage,{deal,...actions})).match(/>Зарезервировать [^<]+ и запустить<\/button>/));
 deal.server!.viewer_role='payer';
 deal.version=2;
 assert.ok(!renderToStaticMarkup(createElement(WaitingPage,{deal,...actions})).match(/>Зарезервировать [^<]+ и запустить<\/button>/));
});
test('a signed incoming contract offers opening it instead of signing a second time',async()=>{
 const deal=await rental();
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
