import {useState} from 'react';
import type {Deal} from '../api/types';
import {request} from '../api/http';
import {Badge,Button,Dialog,Notice} from './ui';
export function ContractStageActions({deal,onChanged}:{deal:Deal;onChanged:(removed:boolean)=>void}){
 const [confirm,setConfirm]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const d=deal.server;
 if(!d)return null;
 const owner=d.viewer_party_id===d.creator_id;
 const closed=d.offer_closed;
 if(closed)return <p role="status">{closed==='withdrawn'?'Предложение отозвано':'Предложение отклонено'}. Подписание недоступно, резерв не создавался.</p>;
 if(d.simulation_id||deal.approvals.length>=2)return null;
 const action=d.sent_at?(owner?'withdraw':'decline'):owner&&d.can_delete?'delete':null;
 if(!action)return null;
 const title=action==='delete'?'Удалить черновик':action==='withdraw'?'Отозвать предложение':'Отклонить';
 return <div className="contract-stage-actions"><Badge status={deal.status}/>{owner&&deal.contract&&d.sent_at&&<a className="button secondary" href={`#/deal/${deal.deal_id}/interview/review`}>Изменить условия</a>}<Button variant="secondary" onClick={()=>{setError('');setConfirm(true);}}>{title}</Button><Dialog open={confirm} onClose={()=>{if(!busy)setConfirm(false);}} title={title+'?'}><p>{action==='delete'?'Черновик будет удалён.':'Эту версию больше нельзя будет подписать. Денежный резерв не создаётся.'}</p>{error&&<Notice tone="danger">{error}</Notice>}<div className="dialog-actions"><Button variant="secondary" disabled={busy} onClick={()=>setConfirm(false)}>Оставить</Button><Button busy={busy} onClick={async()=>{setBusy(true);try{await request(`/deals/${deal.deal_id}/${action}`,{expected_version:deal.version});setConfirm(false);onChanged(action==='delete');}catch(e){setError((e as Error).message);}finally{setBusy(false);}}}>{title}</Button></div></Dialog></div>;
}
