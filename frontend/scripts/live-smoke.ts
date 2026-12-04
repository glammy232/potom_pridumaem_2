import assert from 'node:assert/strict';
import { api, auth, request } from '../src/api/http';
const nativeFetch=globalThis.fetch;
const base=process.env.SMOKE_BASE_URL || 'http://127.0.0.1:5173';
const password='Test-'+crypto.randomUUID();
const jars: Record<string,string>={seller:'',buyer:''};let actor='seller';
globalThis.fetch=async (input,init={})=>{
 const headers=new Headers(init.headers);headers.set('Origin',base);if(jars[actor])headers.set('Cookie',jars[actor]);
 const result=await nativeFetch(base+input,{...init,headers});
 const cookie=result.headers.get('set-cookie');if(cookie)jars[actor]=cookie.split(';')[0];return result;
};
async function main(){
 const suffix=Date.now().toString().slice(-9); const seller='seller_'+suffix,buyer='buyer_'+suffix;
 await auth.login(seller,password,true);
 actor='buyer';await auth.login(buyer,password,true);await auth.topup(10_000_000);
 actor='seller';await auth.me();let deal=await api.createDeal('sale','пример');deal=await api.message(deal.deal_id,'пример');assert.equal(deal.interview_step,4);
 deal=await api.generate(deal.deal_id,deal.version,buyer,{amounts:{amount_minor:4_500_000},accept_escrow:true});assert.equal(deal.verification?.valid,true);assert.equal(deal.contract?.payments[0].amount_minor,4_500_000);
 deal=await api.sendDeal(deal.deal_id,seller,buyer,deal.version);assert.equal(deal.approvals.length,1);
 actor='buyer';await auth.me();const incoming=await api.listDeals();assert(incoming.some(d=>d.deal_id===deal.deal_id));
 deal=await api.getDeal(deal.deal_id);assert(deal.server?.read_at);deal=await api.approve(deal.deal_id,'payer',deal.version,buyer);assert.equal(deal.approvals.length,2);
 deal=await api.start(deal.deal_id,'success');assert.equal(deal.status,'active');let finance=await api.finance(buyer);assert.equal(finance.reserved_minor,4_500_000);assert.equal(finance.available_minor,5_500_000);
 const run=await request('/simulations/'+deal.server!.simulation_id);
 await request(`/simulations/${run.simulation_id}/events`,{event_id:crypto.randomUUID(),expected_revision:run.revision,type:'delivery_confirmed',virtual_time:run.state.virtual_time,payload:{}});
 deal=await api.getDeal(deal.deal_id);assert.equal(deal.status,'completed');
 actor='seller';await auth.me();finance=await api.finance(seller);assert.equal(finance.available_minor,4_500_000);assert(finance.entries.length>0);
 console.log('HTTP adapter through Vite proxy: register → create → verify → send → receive/read → sign → escrow → release → finance: OK');
 console.log('Test users:',seller,buyer,'(random test password, not logged)');
}
main().catch(e=>{console.error(e);process.exitCode=1;});
