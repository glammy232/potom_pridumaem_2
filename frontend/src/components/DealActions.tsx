import { useState } from 'react';
import { LockKeyhole, Trash2 } from 'lucide-react';
import type { Deal } from '../api/types';
import { request } from '../api/http';
import { Button, Dialog, Notice } from './ui';

export function DealActions({deal,onRemoved,onOpen}:{deal:Deal;onRemoved:()=>void;onOpen:(d:Deal)=>void}) {
 const [open,setOpen]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const canDelete=deal.server?.can_delete===true;
 const executing=!!deal.server?.simulation_id&&['active','disputed'].includes(deal.status);
 return <div className="deal-row-actions" onClick={e=>e.stopPropagation()}>
  {canDelete?<button className="icon-button delete-draft-button" onClick={()=>{setError('');setOpen(true);}} aria-label={`Удалить договор «${deal.title}»`} title="Удалить договор до подписания обеими сторонами"><Trash2 size={17}/></button>:executing?<button className="text-button" onClick={()=>onOpen(deal)}>{deal.status==='disputed'?'К спору':'Открыть спор'}</button>:<span className="deal-delete-locked" title="Договоры с двумя подписями и запущенные договоры удалить нельзя" aria-label="Удаление недоступно: договор подписан обеими сторонами или запущен"><LockKeyhole size={16}/></span>}
  <Dialog open={open} onClose={()=>{if(!busy)setOpen(false);}} title={deal.server?.sent_at?"Отозвать и удалить договор?":"Удалить договор?"}><p>«{deal.title}» будет удалён.{deal.server?.sent_at?" Он также исчезнет у получателя, который больше не сможет его подписать.":" Договор ещё не подписан обеими сторонами."}</p>{error&&<Notice tone="danger">{error}</Notice>}<div className="dialog-actions"><Button variant="secondary" disabled={busy} onClick={()=>setOpen(false)}>Оставить</Button><Button className="delete-confirm-button" busy={busy} onClick={async()=>{setBusy(true);setError('');try{await request(`/deals/${deal.deal_id}/delete`,{expected_version:deal.version});setOpen(false);onRemoved();}catch(e){setError((e as Error).message);}finally{setBusy(false);}}}>{deal.server?.sent_at?"Отозвать и удалить":"Удалить договор"}</Button></div></Dialog>
 </div>;
}
