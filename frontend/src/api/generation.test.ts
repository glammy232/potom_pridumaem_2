import test from 'node:test';
import assert from 'node:assert/strict';
import type { Deal } from './types';
import { generationStart,generationError } from './generation';
test('rental generation uses agreed start even when demo clock differs',()=>{
 const deal={template:'rental',server:{terms:{starts_at:'2027-02-01T00:00:00Z'}}} as Deal;
 assert.equal(generationStart(deal,'2026-12-01T00:00:00Z'),'2027-02-01T00:00:00Z');
 assert.equal(generationStart({...deal,template:'sale'},'2026-12-01T00:00:00Z'),'2026-12-01T00:00:00Z');
});
test('generation displays actionable validation error instead of generic repair budget',()=>{
 const message=generationError({status:'rejected',explanation:'Draft failed after the allowed repair budget.',validation_errors:[{message:'INVALID_SCHEDULE: 1–12 months required'}]});
 assert.match(message,/годы начала/);assert.ok(!message.includes('repair'));
});
