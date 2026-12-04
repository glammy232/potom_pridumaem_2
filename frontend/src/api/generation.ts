import type { Deal } from './types';
export function generationStart(deal:Deal,virtualTime:string):string {
 return deal.template==='rental' ? deal.server?.terms?.starts_at || virtualTime : virtualTime;
}
export function generationError(result:Record<string,any>):string {
 if(result.explanation==='CLOCK_CHANGED')return 'Пока составлялся договор, время эмулятора изменилось. Повторите проверку перед подписью.';
 const errors: {message:string}[]=result.validation_errors || [];
 const detail=errors.map(e=>e.message).join('; ');
 if(detail.includes('full rental months'))return 'Срок аренды считается месяцами от даты начала. Уточните дату окончания или число месяцев в чате.';
 if(detail.includes('1–12 months'))return 'Срок аренды должен составлять от 1 до 12 месяцев. Проверьте годы начала и окончания в чате.';
 if(detail.includes('initial time equals start')||detail.includes('initial time must equal rental start'))return 'Дата запуска не совпала с началом аренды. Обновите страницу и повторите проверку.';
 if(detail.includes('handover must precede'))return 'Передачу объекта нужно подтвердить до следующего платежа или конца аренды. Уточните срок передачи в чате.';
 if(detail.includes('initial time must precede deadline'))return 'Срок подтверждения уже наступил по времени эмулятора. Укажите более поздний срок в чате.';
 if(detail)return `Договор не прошёл проверку: ${detail}`;
 if(result.status==='needs_clarification')return 'Нужно уточнить условия сделки. Вернитесь в чат и проверьте замечания.';
 if(result.status==='failed')return 'Не удалось получить договор от AI. Условия сохранены; попробуйте повторить проверку.';
 return 'Договор не прошёл проверку. Проверьте условия в чате и повторите попытку.';
}
