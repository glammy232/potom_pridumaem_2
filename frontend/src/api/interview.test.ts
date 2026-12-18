import test from 'node:test';
import assert from 'node:assert/strict';
import { interviewState, displayTerm } from './interview';

test('missing conditions explain disabled action regardless of the agent saying ready',()=>{
 const state=interviewState('rental',{ready_for_generation:false,terms:{subject:'Квартира',monthly_amount_minor:2500000}});
 assert.equal(state.ready,false);assert.equal(state.next,'starts_at');assert.equal(state.complete,2);
 assert.equal((state.question.match(/\?/g)||[]).length,1);
 assert.equal(state.fields.length,9);
});
test('even inconsistent readiness cannot unlock a contract with missing fields',()=>{
 assert.equal(interviewState('sale',{ready_for_generation:true,terms:{subject:'Ноутбук'}}).ready,false);
 const terms={subject:'Ноутбук',amount_minor:4500000,confirmation_deadline_at:'2026-12-15T13:00:00Z'};
 assert.equal(interviewState('sale',{ready_for_generation:true,terms}).ready,true);
 assert.equal(interviewState('sale',{ready_for_generation:true,terms,conflicting_fields:[{path:'/terms/amount_minor',message:'Спорная цена'}]}).ready,false);
});
test('zero deposit is collected and values are readable in rubles',()=>{
 const state=interviewState('rental',{terms:{deposit_minor:0}});
 assert.equal(state.complete,1);assert.ok(!state.missing.includes('deposit_minor'));
 assert.match(displayTerm('monthly_amount_minor',2500000),/25\s?000/);
 assert.equal(displayTerm('late_policy_preset','none'),'Без пени');
});

test('multi-year rental prompts for the year instead of unlocking generation',()=>{
 const state=interviewState('rental',{terms:{starts_at:'2023-09-01T00:00:00Z',ends_at_exclusive:'2027-03-01T00:00:00Z'},ready_for_generation:true});
 assert.equal(state.ready,false);assert.equal(state.next,'starts_at');assert.match(state.question,/год/);
});

test('current emulator context blocks rental start mismatch and explains it before generation',()=>{
 const state=interviewState('rental',{execution_context:{virtual_time:'2026-12-01T00:00:00Z'},terms:{starts_at:'2026-09-01T00:00:00Z',ends_at_exclusive:'2027-03-01T00:00:00Z'},ready_for_generation:true});
 assert.equal(state.ready,false);assert.match(state.question,/Время эмулятора/);assert.match(state.question,/01.12.2026/);
});

test('money confirmation accepts grouped rubles and converts exactly to minor units',async()=>{
 const {parseRubles}=await import('./interview');
 assert.equal(parseRubles('7 000'),700000);assert.equal(parseRubles('100,50'),10050);
 assert.equal(parseRubles('7000 за м²'),null);assert.equal(parseRubles(''),null);
 assert.equal(parseRubles('10000000,01'),null);
});

test('rental asks dates before other fields and permits an agreed future start',()=>{
 const empty=interviewState('rental',{terms:{subject:'Квартира'}});
 assert.equal(empty.next,'starts_at');
 const started=interviewState('rental',{terms:{starts_at:'2027-01-01T00:00:00Z'},execution_context:{virtual_time:'2026-12-01T00:00:00Z'}});
 assert.equal(started.next,'ends_at_exclusive');
 assert.match(started.question,/срок в месяцах/);
 assert.equal(started.conflicts.length,0);
});


test('rental needs the address collected in chat before opening review',()=>{
 const terms={subject:'Квартира',monthly_amount_minor:2500000,starts_at:'2027-01-01T00:00:00Z',ends_at_exclusive:'2027-07-01T00:00:00Z',payment_day:7,deposit_minor:0,handover_deadline_at:'2027-01-03T00:00:00Z',late_policy_preset:'none'};
 const missing=interviewState('rental',{terms,ready_for_generation:true});
 assert.equal(missing.ready,false); assert.equal(missing.next,'property_address'); assert.match(missing.question,/адрес/);
 const collected=interviewState('rental',{terms,ready_for_generation:true,property_address:'г. Екатеринбург, ул. Славянская, д. 12, кв. 34'});
 assert.equal(collected.ready,true); assert.equal(collected.complete,9);
 assert.equal(collected.terms.subject,'Квартира');
});

test('exclusive rental boundary preserves exact local date and time',()=>{
 assert.match(displayTerm('ends_at_exclusive','2028-07-31T19:00:00Z','Asia/Yekaterinburg'),/1 авг.*2028.*00:00.*Asia\/Yekaterinburg/);
 assert.doesNotMatch(displayTerm('ends_at_exclusive','2028-07-31T19:00:00Z','Asia/Yekaterinburg'),/включительно/);
});

test('review calendar inputs use deal zone instead of browser zone',async()=>{
 const {calendarInput}=await import('../components/ReviewTermsEditor');
 assert.equal(calendarInput('2028-01-31T19:00:00Z','Asia/Yekaterinburg'),'2028-02-01T00:00:00');
 assert.equal(calendarInput('2028-07-31T18:59:59Z','Asia/Yekaterinburg',true),'2028-07-31');
});
