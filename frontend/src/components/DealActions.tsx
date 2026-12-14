import type {Deal} from '../api/types';
import {ContractStageActions} from './ContractStageActions';
export function DealActions({deal,onRemoved,onOpen}:{deal:Deal;onRemoved:()=>void;onOpen:(d:Deal)=>void}){
 if(deal.server?.simulation_id&&['active','disputed'].includes(deal.status))return <button className="text-button" onClick={e=>{e.stopPropagation();onOpen(deal);}}>{deal.status==='disputed'?'К спору':'Открыть спор'}</button>;
 return <div onClick={e=>e.stopPropagation()}><ContractStageActions deal={deal} onChanged={()=>onRemoved()}/></div>;
}
