import type {Deal} from '../api/types';
export function FieldSource({deal,field}:{deal:Deal;field:string}) {
 const p=deal.server?.field_provenance?.[field];
 const evidence=p?.evidence||[];
 if(p?.origin==='manual')return <small className="field-source">Источник: ручная правка · версия {deal.version}</small>;
 if(evidence.length)return <details className="field-source"><summary>Источник: {evidence.some((e:any)=>e.source==='message')?'переписка':evidence.some((e:any)=>e.source==='listing')?'объявление':'личное AI-интервью'}</summary>{evidence.map((e:any,i:number)=><blockquote key={i}><small>{e.source==='listing'?'Объявление':e.source==='interview'?'Ваше уточнение':`Реплика ${e.seq?'№'+e.seq:e.id}`}</small><p>{e.quote}</p></blockquote>)}</details>;
 if(deal.server?.extraction_candidates?.fields?.[field]?.evidence?.length){const data={...deal,server:{...deal.server,field_provenance:{...deal.server.field_provenance,[field]:deal.server.extraction_candidates.fields[field]}}};return <FieldSource deal={data} field={field}/>;}
 if(p?.origin==='listing')return <small className="field-source">Источник: объявление</small>;
 return <small className="field-source">Источник: {deal.server?.marketplace_conversation_id?'уточнение условий':'личное AI-интервью'}</small>;
}
