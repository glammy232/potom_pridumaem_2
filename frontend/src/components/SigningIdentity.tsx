import { useEffect, useState } from 'react';
import { auth } from '../api/http';
import { Notice } from './ui';
export function useSigningName() {
 const [name,setName]=useState<string|null>(null);
 useEffect(()=>{auth.me().then(user=>setName(user?.full_name||'')).catch(()=>setName(''));},[]);
 return name;
}
export function SigningIdentity({name}:{name:string|null}) {
 return name===null?<p className="muted">Загружаем данные подписанта…</p>:name?<p className="signer-name">Подписант: <strong>{name}</strong></p>:<Notice tone="amber">Для подписи нужны фамилия и имя. <a href="#/profile" onClick={()=>sessionStorage.setItem('profile-return',window.location.hash)}>Заполнить в профиле</a></Notice>;
}
