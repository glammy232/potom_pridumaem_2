import {useEffect,useRef,useState} from 'react';
import {Bell,ChevronDown,UserRound,Palette} from 'lucide-react';
import {request} from '../api/http';
type Item={id:string;title:string;text:string;path:string;date:string;read:boolean};
export function HeaderMenus({login,navigate}:{login:string;navigate:(path:string)=>void}) {
 const [open,setOpen]=useState('');const [items,setItems]=useState<Item[]>([]);const [error,setError]=useState('');const root=useRef<HTMLDivElement>(null);
 const load=()=>request('/me/notifications').then(v=>{setItems(v.items);setError('');}).catch(()=>setError('Не удалось загрузить уведомления'));
 useEffect(()=>{void load();const timer=setInterval(load,15000);const close=(e:PointerEvent)=>{if(!root.current?.contains(e.target as Node))setOpen('');};const esc=(e:KeyboardEvent)=>{if(e.key==='Escape')setOpen('');};document.addEventListener('pointerdown',close);document.addEventListener('keydown',esc);return()=>{clearInterval(timer);document.removeEventListener('pointerdown',close);document.removeEventListener('keydown',esc);};},[]);
 const read=async(ids:string[])=>{try{await request('/me/notifications/read',{ids});await load();}catch{setError('Не удалось отметить уведомления');}};
 const go=(path:string)=>{setOpen('');navigate(path);};const unread=items.filter(i=>!i.read).length;
 return <div className="header-right header-menus" ref={root}>
 <button className="icon-button notification-bell" aria-label={`Уведомления${unread?`, непрочитанных: ${unread}`:''}`} aria-expanded={open==='notices'} onClick={()=>setOpen(open==='notices'?'':'notices')}><Bell size={21}/>{unread>0&&<b>{unread>99?'99+':unread}</b>}</button>
 <button className="profile profile-button" aria-label="Меню профиля" aria-expanded={open==='profile'} onClick={()=>setOpen(open==='profile'?'':'profile')}><span className="profile-avatar">{login[0]?.toUpperCase()}</span><span>{login}</span><ChevronDown size={16}/></button>
 {open==='profile'&&<div className="header-dropdown profile-dropdown"><button onClick={()=>go('/profile/account')}><UserRound size={18}/>Аккаунт</button><button onClick={()=>go('/profile/appearance')}><Palette size={18}/>Оформление</button></div>}
 {open==='notices'&&<section className="header-dropdown notifications-dropdown" aria-label="Уведомления"><div className="notifications-title"><h2>Уведомления</h2>{unread>0&&<button className="text-button" onClick={()=>void read(items.filter(i=>!i.read).map(i=>i.id))}>Прочитать все</button>}</div>{error&&<p role="alert">{error}</p>}{!items.length&&!error&&<p>Пока нет уведомлений</p>}{items.map(i=><button key={i.id} className={`notification-item ${i.read?'':'unread'}`} onClick={()=>{void read([i.id]);go(i.path);}}><strong>{i.title}</strong><span>{i.text}</span><time>{new Date(i.date).toLocaleString('ru-RU',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'})}</time></button>)}</section>}
 </div>;
}
