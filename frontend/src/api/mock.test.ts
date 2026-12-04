import test from 'node:test';
import assert from 'node:assert/strict';
import { createMockApi, STORAGE_KEY } from './mock';
import type { PaymentApi, Scenario } from './types';
async function generated(api: PaymentApi) {
  let d = await api.createDeal('rental', 'Сдать квартиру за 25 тысяч рублей');
  await assert.rejects(api.generate(d.deal_id, 1), /уточните/);
  for (let i = 0; i < 4; i++) d = await api.message(d.deal_id, 'Ответ из примера');
  return api.generate(d.deal_id, d.version);
}
test('interview, versioned approvals and simulation gate', async () => {
  const api = createMockApi(undefined, 0); let d = await generated(api);
  assert.match(d.verification!.dsl_sha256, /^[a-f0-9]{64}$/);
  await assert.rejects(api.start(d.deal_id, 'success'), /обеих сторон/);
  d = await api.approve(d.deal_id, 'payee', 1);
  d = await api.approve(d.deal_id, 'payee', 1);
  assert.equal(d.approvals.length, 1);
  await assert.rejects(api.start(d.deal_id, 'success'));
  d = await api.approve(d.deal_id, 'payer', 1);
  assert.equal(d.status, 'ready');
  d = await api.start(d.deal_id, 'success'); assert.equal(d.status, 'active');
  await assert.rejects(api.revise(d.deal_id), /нельзя изменить/);
});
test('revision invalidates verification and approvals', async () => {
  const api = createMockApi(undefined, 0); let d = await generated(api);
  await api.approve(d.deal_id, 'payee', 1); d = await api.revise(d.deal_id);
  assert.equal(d.version, 2); assert.equal(d.verification, null); assert.deepEqual(d.approvals, []);
  await assert.rejects(api.approve(d.deal_id, 'payer', 1), /устаревшей/);
  await assert.rejects(api.start(d.deal_id, 'success'));
});
test('all rental fixture balances conserve funds; final step is idempotent', async () => {
  const api = createMockApi(undefined, 0);
  for (const scenario of ['success', 'late', 'dispute'] as Scenario[]) {
    let d = await api.start('rental-active', scenario);
    for (let i = 0; i < 10; i++) {
      const s = await api.snapshot(d); assert.equal(s.payer + s.payee + s.escrow, s.total);
      assert.ok([s.payer, s.payee, s.escrow].every(v => Number.isSafeInteger(v) && v >= 0));
      d = await api.step(d.deal_id);
    }
    const before = await api.snapshot(d); d = await api.step(d.deal_id);
    assert.deepEqual(await api.snapshot(d), before);
  }
});
test('storage survives reload and broken cache falls back to examples', async () => {
  const map = new Map<string, string>();
  const storage = { getItem: (k: string) => map.get(k) ?? null, setItem: (k: string,v: string) => { map.set(k,v); } };
  const api = createMockApi(storage, 0); const d = await generated(api);
  assert.equal((await createMockApi(storage, 0).getDeal(d.deal_id)).status, 'verified');
  map.set(STORAGE_KEY, '{broken'); assert.equal((await createMockApi(storage, 0).listDeals()).length, 5);
});
test('one-off fixture supports payout and refund; late scenario is rejected', async () => {
  const api = createMockApi(undefined, 0); await api.approve('sale-pending', 'payer', 1);
  await assert.rejects(api.start('sale-pending', 'late'), /регулярном/);
  for (const scenario of ['success', 'dispute'] as Scenario[]) {
    let d = await api.start('sale-pending', scenario);
    for (let i = 0; i < 5; i++) { const s = await api.snapshot(d); assert.equal(s.payer+s.payee+s.escrow,s.total); d=await api.step(d.deal_id); }
    const s = await api.snapshot(d); assert.equal(s.escrow,0);
  }
});
test('batch answers are atomic, preserved and version checked', async () => {
  const api = createMockApi(undefined, 0);
  for (const template of ['rental', 'sale', 'service'] as const) {
    let d = await api.createDeal(template, 'Полное описание новой сделки');
    const answers = [0, 1, 2, 3].map(index => ({ index, text: `Условие ${index + 1}` }));
    await assert.rejects(api.answerFields(d.deal_id, answers, 2), /Версия/);
    await assert.rejects(api.answerFields(d.deal_id, [{ index: 0, text: 'Ответ' }, { index: 1, text: ' ' }], 1), /Заполните/);
    assert.equal((await api.getDeal(d.deal_id)).interview_step, 0);
    d = await api.answerFields(d.deal_id, answers, 1);
    assert.equal(d.interview_step, 4);
    assert.equal(d.messages.filter(m => m.role === 'user').length, 2);
    for (const a of answers) assert.ok(d.messages.at(-2)!.content.includes(a.text));
    assert.equal((await api.generate(d.deal_id, 1)).status, 'verified');
  }
});
test('batch answers complete an interview started in chat', async () => {
  const api = createMockApi(undefined, 0);
  let d = await api.createDeal('rental', 'Условия аренды квартиры');
  d = await api.message(d.deal_id, 'Первый ответ');
  await assert.rejects(api.answerFields(d.deal_id, [{ index: 2, text: 'Пропущено поле' }], 1), /Заполните/);
  d = await api.answerFields(d.deal_id, [1, 2, 3].map(index => ({ index, text: `Ответ ${index}` })), 1);
  assert.equal(d.interview_step, 4);
});
test('send signs initiator and binds the recipient; only recipient may approve', async () => {
  const api = createMockApi(undefined, 0);
  let d = await generated(api);
  const oldHash = d.verification!.dsl_sha256;
  await assert.rejects(api.sendDeal(d.deal_id, '', 'ivan_01', 1), /Войдите/);
  await assert.rejects(api.sendDeal(d.deal_id, 'anna_01', 'ANNA_01', 1), /другого/);
  await assert.rejects(api.sendDeal(d.deal_id, 'anna_01', 'ivan_01', 2), /Версия/);
  assert.equal((await api.getDeal(d.deal_id)).approvals.length, 0);
  d = await api.sendDeal(d.deal_id, ' Anna_01 ', ' IVAN_01 ', 1);
  assert.equal(d.status, 'awaiting_approval');
  assert.equal(d.sender_login, 'anna_01'); assert.equal(d.recipient_login, 'ivan_01');
  assert.equal(d.approvals.length, 1);
  assert.notEqual(d.verification!.dsl_sha256, oldHash);
  assert.equal(d.approvals[0].dsl_sha256, d.verification!.dsl_sha256);
  assert.deepEqual(await api.sendDeal(d.deal_id, 'anna_01', 'ivan_01', 1), d);
  await assert.rejects(api.sendDeal(d.deal_id, 'anna_01', 'someone_else', 1), /уже отправлен/);
  await assert.rejects(api.approve(d.deal_id, 'payer', 1, 'anna_01'), /участника/);
  d = await api.approve(d.deal_id, 'payer', 1, 'ivan_01');
  assert.equal(d.status, 'ready');
  assert.equal(d.approvals[1].dsl_sha256, d.approvals[0].dsl_sha256);
});
test('revising a sent contract clears recipient and both signatures', async () => {
  const api = createMockApi(undefined, 0);
  let d = await generated(api);
  d = await api.sendDeal(d.deal_id, 'anna_01', 'ivan_01', 1);
  d = await api.revise(d.deal_id);
  assert.equal(d.sender_login, undefined); assert.equal(d.recipient_login, undefined);
  assert.equal(d.version, 2); assert.deepEqual(d.approvals, []);
  await assert.rejects(api.sendDeal(d.deal_id, 'anna_01', 'other_user', 2), /проверенный/);
});
