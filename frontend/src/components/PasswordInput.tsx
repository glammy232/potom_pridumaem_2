import { useEffect, useState, type InputHTMLAttributes } from 'react';
import { Eye, EyeOff } from 'lucide-react';

export function PasswordInput(props: Omit<InputHTMLAttributes<HTMLInputElement>, 'type'>) {
 const [visible,setVisible]=useState(false);
 useEffect(()=>{if(!props.value)setVisible(false);},[props.value]);
 return <span className="password-input"><input {...props} type={visible?'text':'password'}/><button type="button" disabled={props.disabled} onClick={()=>setVisible(v=>!v)} aria-label={visible?'Скрыть пароль':'Показать пароль'} aria-pressed={visible} title={visible?'Скрыть пароль':'Показать пароль'}>{visible?<EyeOff size={19}/>:<Eye size={19}/>}</button></span>;
}
