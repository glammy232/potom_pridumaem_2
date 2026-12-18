import {useEffect,useRef,useState} from 'react';
import {Bell,ChevronDown,UserRound,Palette,X} from 'lucide-react';
import {request} from '../api/http';
type Item={id:string;title:string;text:string;path:string;date:string;read:boolean};
function NotificationCenter({open,items,error,unread,onClose,onRead,onGo}:{open:boolean;items:Item[];error:string;unread:number;onClose:()=>void;onRead:(ids:string[])=>void;onGo:(path:string)=>void}) {
 return <section className="header-dropdown notifications-dropdown notification-center" data-state={open?'open':'closed'} aria-hidden={!open} inert={!open} aria-label="Центр уведомлений">
  <div className="notifications-title"><h2>Центр уведомлений</h2><button className="icon-button" aria-label="Закрыть уведомления" onClick={onClose}><X size={20}/></button></div>
  {unread>0&&<button className="text-button notifications-read-all" onClick={()=>onRead(items.filter(i=>!i.read).map(i=>i.id))}>Прочитать все</button>}
  {error&&<p role="alert" className="notification-empty">{error}</p>}
  {!items.length&&!error&&<div className="notification-empty"><Bell size={28}/><strong>Пока нет уведомлений</strong></div>}
  <div className="notification-list">{items.map(item=><button key={item.id} className={`notification-item ${item.read?'':'unread'}`} onClick={()=>{onRead([item.id]);onGo(item.path);}}>
    <span className="notification-symbol"><Bell size={22}/></span><span className="notification-copy"><span className="notification-card-heading"><strong>{item.title}</strong><time dateTime={item.date}>{new Date(item.date).toLocaleString('ru-RU',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'})}</time></span><span className="notification-text">{item.text}</span></span>
  </button>)}</div>
 </section>;
}
export function HeaderMenus({login,navigate}:{login:string;navigate:(path:string)=>void}) {
 const [open,setOpen]=useState('');const [items,setItems]=useState<Item[]>([]);const [error,setError]=useState('');const root=useRef<HTMLDivElement>(null);const bell=useRef<HTMLButtonElement>(null);
 const load=()=>request('/me/notifications').then(v=>{setItems(v.items);setError('');}).catch(()=>setError('Не удалось загрузить уведомления'));
 useEffect(()=>{void load();const timer=setInterval(load,15000);const close=(e:PointerEvent)=>{if(!root.current?.contains(e.target as Node))setOpen('');};const esc=(e:KeyboardEvent)=>{if(e.key==='Escape'){setOpen('');bell.current?.focus();}};document.addEventListener('pointerdown',close);document.addEventListener('keydown',esc);return()=>{clearInterval(timer);document.removeEventListener('pointerdown',close);document.removeEventListener('keydown',esc);};},[]);
 const read=async(ids:string[])=>{try{await request('/me/notifications/read',{ids});await load();}catch{setError('Не удалось отметить уведомления');}};
 const go=(path:string)=>{setOpen('');navigate(path);};const unread=items.filter(i=>!i.read).length;
 return <div className="header-right header-menus" ref={root}>
 <button ref={bell} className="icon-button notification-bell" aria-label={`Уведомления${unread?`, непрочитанных: ${unread}`:''}`} aria-expanded={open==='notices'} onClick={()=>setOpen(open==='notices'?'':'notices')}><Bell size={21}/>{unread>0&&<b>{unread>99?'99+':unread}</b>}</button>
 <button className="profile profile-button" aria-label="Меню профиля" aria-expanded={open==='profile'} onClick={()=>setOpen(open==='profile'?'':'profile')}><span className="profile-avatar">{login[0]?.toUpperCase()}</span><span>{login}</span><ChevronDown size={16}/></button>
 {open==='profile'&&<div className="header-dropdown profile-dropdown"><button onClick={()=>go('/profile/account')}><UserRound size={18}/>Аккаунт</button><button onClick={()=>go('/profile/appearance')}><Palette size={18}/>Оформление</button></div>}
 <NotificationCenter open={open==='notices'} items={items} error={error} unread={unread} onClose={()=>{setOpen('');bell.current?.focus();}} onRead={ids=>void read(ids)} onGo={go}/>
 </div>;
}
