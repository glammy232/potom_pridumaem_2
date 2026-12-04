import test from 'node:test';
import assert from 'node:assert/strict';
import { createMockApi } from './mock';
import { daysUntil, fundingPlan, projectFinance, type FinanceEvent } from './finance';
import { rentalScenarios } from '../data/fixtures';

const now = '2026-12-29T12:00:00Z';
test('rental: paid periods disappear, deposit never funds the next payment', async () => {
  const d = await createMockApi(undefined, 0).getDeal('rental-active');
  const overview = projectFinance([d], new Map([[d.deal_id, rentalScenarios.success[1]]]), '', now);
  assert.equal(overview.events[0].due_at, '2027-01-01T00:00:00Z');
  assert.equal(overview.events.length, 5);
  assert.equal(overview.events[0].reserved_minor, 0);
  assert.equal(overview.reserved_minor, 2_500_000);
  assert.equal(overview.available_minor, null);
  assert.equal(fundingPlan(overview.events, 1_000_000, now).shortfall_minor, 1_500_000);
  assert.equal(daysUntil(overview.events[0].due_at!, now), 3);
});
test('only two-party accepted contracts create reminders; disputes are excluded from funding', async () => {
  const api = createMockApi(undefined, 0);
  const pending = await api.getDeal('sale-pending');
  const disputed = await api.getDeal('rental-dispute');
  const result = projectFinance([pending, disputed], new Map([[disputed.deal_id, rentalScenarios.dispute[2]]]), '', now);
  assert.ok(result.events.every(e => e.deal_id === disputed.deal_id && e.blocked));
  assert.equal(fundingPlan(result.events, 0, now).required_minor, 0);
});
test('expected income and reserves of other obligations do not cover outgoing payments', () => {
  const base: FinanceEvent = { id: 'a', deal_id: 'a', title: 'A', direction: 'outgoing', due_at: '2027-01-01T00:00:00Z', amount_minor: 3_000_000, reserved_minor: 0, conditional: false, blocked: false, note: '' };
  const events = [base, { ...base, id: 'b', amount_minor: 2_000_000, reserved_minor: 2_000_000 }, { ...base, id: 'c', direction: 'incoming' as const, amount_minor: 9_000_000 }];
  assert.deepEqual(fundingPlan(events, 1_000_000, now), { required_minor: 3_000_000, shortfall_minor: 2_000_000 });
  assert.equal(fundingPlan(events, null, now).shortfall_minor, null);
});
test('beneficiary sees payment escrow separately; deposit is not promised income', async () => {
  const d = await createMockApi(undefined, 0).getDeal('rental-active');
  d.sender_login = 'anna'; d.recipient_login = 'ivan';
  const result = projectFinance([d], new Map([[d.deal_id, rentalScenarios.success[0]]]), 'anna', now);
  assert.equal(result.reserved_minor, 0);
  assert.equal(result.incoming_reserved_minor, 2_500_000);
  assert.ok(result.events.every(e => e.direction === 'incoming'));
  assert.equal(projectFinance([d], new Map(), 'stranger', now).events.length, 0);
});
test('ready rental includes first payment and deposit, but creates no reserve at approval', async () => {
  const d = await createMockApi(undefined, 0).getDeal('rental-active');
  d.status = 'ready';
  const result = projectFinance([d], new Map(), '', '2026-11-29T00:00:00Z');
  assert.equal(result.events[0].amount_minor, 5_000_000);
  assert.equal(result.events[0].due_at, d.contract!.term.starts_at);
  assert.equal(result.reserved_minor, 0);
  assert.equal(fundingPlan(result.events, 0, '2026-11-29T00:00:00Z').shortfall_minor, 5_000_000);
});
test('one-off payout is conditional; deadline never becomes a guaranteed payment date', async () => {
  const api = createMockApi(undefined, 0);
  let d = await api.approve('sale-pending', 'payer', 1);
  d = await api.start(d.deal_id, 'success');
  const result = projectFinance([d], new Map([[d.deal_id, await api.snapshot(d)]]), '', '2026-12-01T00:00:00Z');
  assert.equal(result.events[0].conditional, true);
  assert.equal(result.events[0].reserved_minor, 2_500_000);
  assert.equal(fundingPlan(result.events, 0, result.as_of).required_minor, 0);
  assert.equal(daysUntil(result.events[0].due_at!, result.as_of), 3);
});
