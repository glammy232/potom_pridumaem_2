import {rentalEnd} from '../components/ui';
import type { Template } from './types';
export const fieldLabels: Record<string, string> = {
 property_address:'Адрес объекта', subject:'Предмет сделки', amount_minor:'Стоимость', monthly_amount_minor:'Платёж в месяц', deposit_minor:'Залог',
 confirmation_deadline_at:'Срок подтверждения получения', acceptance_deadline_at:'Срок приёмки', acceptance_criteria:'Критерии приёмки',
 starts_at:'Начало аренды', ends_at_exclusive:'Окончание аренды', payment_day:'День платежа', handover_deadline_at:'Ключи и заселение до', late_policy_preset:'Просрочка',
};
export const templateFields: Record<Template, string[]> = {
 sale:['subject','amount_minor','confirmation_deadline_at'],
 service:['subject','amount_minor','acceptance_criteria','acceptance_deadline_at'],
 rental:['subject','monthly_amount_minor','starts_at','ends_at_exclusive','payment_day','deposit_minor','handover_deadline_at','late_policy_preset'],
};
export const fieldQuestions: Record<string,string> = {
 property_address:'Укажите полный адрес объекта: населённый пункт, улицу, дом и квартиру, если она есть.', subject:'Что именно передаётся или выполняется по сделке?', amount_minor:'Какова полная стоимость сделки в рублях?',
 monthly_amount_minor:'Какова ежемесячная плата в рублях?', deposit_minor:'Какой размер залога в рублях? Если залог не нужен, укажите 0.',
 confirmation_deadline_at:'До какой даты и времени покупатель должен подтвердить получение? Укажите часовой пояс.',
 acceptance_deadline_at:'До какой даты и времени заказчик должен подтвердить приёмку? Укажите часовой пояс.',
 acceptance_criteria:'По каким конкретным критериям заказчик примет результат?',
 starts_at:'С какой даты начинается аренда? Укажите год и часовой пояс.',
 ends_at_exclusive:'До какой даты длится аренда? Можно вместо даты указать срок в месяцах.',
 payment_day:'Какого числа каждого месяца вносить платёж? Выберите день с 1 по 31.',
 handover_deadline_at:'Когда арендатор должен получить ключи и подтвердить, что может заселяться? После этого оплата первого месяца уйдёт арендодателю. Укажите дату и время.',
 late_policy_preset:'Какие правила просрочки выбираете: без пени или стандартные — 3 дня без пени, затем 0,1% в день с пределом 10% платежа?',
};
export function interviewState(template:Template, server:Record<string,any> = {}) {
 const fields=template==='rental'?['subject','property_address',...templateFields[template].filter(key=>key!=='subject')]:templateFields[template], terms={...(server.terms || {}),...(server.property_address?{property_address:server.property_address}:{})};
 const conflicts: {path:string;message:string}[]=[...(server.conflicting_fields || [])];
 if(template==='rental'&&terms.starts_at&&terms.ends_at_exclusive){
  const start=new Date(terms.starts_at),end=new Date(terms.ends_at_exclusive);
  const months=(end.getUTCFullYear()-start.getUTCFullYear())*12+end.getUTCMonth()-start.getUTCMonth();
  if((months<1||months>12)&&!conflicts.some(c=>c.path==='/terms/starts_at'))conflicts.unshift({path:'/terms/starts_at',message:'По сохранённым датам срок аренды выходит за допустимые 1–12 месяцев. С какого года начинается аренда?'});
 }
 const clock=server.execution_context?.virtual_time;
 if(clock){
  const current=new Date(clock), readable=current.toLocaleString('ru-RU',{timeZone:'UTC'})+' UTC';
  const key=template==='rental'?'starts_at':template==='sale'?'confirmation_deadline_at':'acceptance_deadline_at';
  if(terms[key]&&(template==='rental'?new Date(terms[key]).getTime()<current.getTime():new Date(terms[key]).getTime()<=current.getTime())){
   const message=template==='rental'?`Время эмулятора: ${readable}. Начало аренды уже прошло относительно времени эмулятора. Выберите дату не раньше этого времени. Какую дату начала согласуем?`:`Время эмулятора: ${readable}. Срок подтверждения уже наступил. Какую более позднюю дату согласуем?`;
   const index=conflicts.findIndex(c=>c.path==='/terms/'+key);if(index>=0)conflicts.splice(index,1);
   conflicts.unshift({path:'/terms/'+key,message});
  }
 }
 const missing=fields.filter(key=>!Object.hasOwn(terms,key));
 const active=server.active_question_version===server.version?server.active_question?.field:undefined;
 const next=conflicts[0]?.path.replace('/terms/','') || (missing.includes(active)?active:undefined) || (template==='rental'?['starts_at','ends_at_exclusive'].find(key=>missing.includes(key)):undefined) || missing[0];
 const ready=server.ready_for_generation===true && !missing.length && !conflicts.length;
 const question=server.unit_price_pending&&next==='amount_minor'?'Сейчас указана ставка за единицу. Какова согласованная полная стоимость всей работы или покупки в рублях?':conflicts[0]?.message.startsWith('Время эмулятора:') ? conflicts[0].message : conflicts.length ? `Нужно согласовать «${fieldLabels[next] || 'условие'}». ${conflicts[0].message.replace(/\?[^?]*$/s,'?')}` : fieldQuestions[next] || 'Уточните условия, которые хотите изменить.';
 return {fields,terms,conflicts,missing,next,ready,question,complete:fields.filter(k=>Object.hasOwn(terms,k)&&!conflicts.some(c=>c.path==='/terms/'+k)).length};
}
export function displayTerm(key:string,value:unknown,timeZone='UTC'):string {
 if(value===undefined)return 'Ещё не уточнили';
 if(key.endsWith('_minor')) return new Intl.NumberFormat('ru-RU',{style:'currency',currency:'RUB',maximumFractionDigits:2}).format(Number(value)/100);
 if(key==='late_policy_preset')return value==='standard'?'Стандартные правила':'Без пени';
 if(key==='payment_day')return `${value}-го числа${Number(value)>28?' (в коротком месяце — в последний день)':''}`;
 if(key==='ends_at_exclusive')return rentalEnd(String(value),timeZone);
 if(key.endsWith('_at'))return new Date(String(value)).toLocaleString('ru-RU',{timeZone,day:'numeric',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit'})+` (${timeZone})`;
 return Array.isArray(value)?value.join('; '):String(value);
}

export function parseRubles(value:string):number|null {
 const normalized=value.replace(/\s/g,'').replace(',','.');
 if(!/^\d+(?:\.\d{1,2})?$/.test(normalized))return null;
 const [whole,fraction='']=normalized.split('.');
 const minor=Number(whole)*100+Number(fraction.padEnd(2,'0'));
 return Number.isSafeInteger(minor)&&minor<=1_000_000_000?minor:null;
}
