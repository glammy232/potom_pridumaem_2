import { useEffect, useRef, type ButtonHTMLAttributes, type ReactNode } from 'react';
import { Check, CheckCheck, CircleCheck, Clock3, FileText, House, Laptop, ShieldCheck, Sparkles, Wrench, X, type LucideIcon } from 'lucide-react';
import type { Status, Template } from '../api/types';

export const money = (minor: number) => new Intl.NumberFormat('ru-RU', { style: 'currency', currency: 'RUB', maximumFractionDigits: 2 }).format(minor / 100);
export const plural=(n:number,one:string,few:string,many:string)=>`${n} ${n%100>=11&&n%100<=14?many:n%10===1?one:n%10>=2&&n%10<=4?few:many}`;
export const rentalEnd=(value:string,timeZone='UTC')=>{
 const date=new Date(value),parts=new Intl.DateTimeFormat('en-GB',{timeZone,hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'}).format(date);
 if(parts==='00:00:00')return `${fullDate(new Date(date.getTime()-1).toISOString(),timeZone)} включительно`;
 return `${date.toLocaleString('ru-RU',{timeZone})} (не включая этот момент)`;
};
export const fullDate = (value: string, timeZone = 'UTC') => new Date(value).toLocaleDateString('ru-RU', { day: 'numeric', month: 'long', year: 'numeric', timeZone });
export const templateIcons: Record<Template, LucideIcon> = { rental: House, sale: Laptop, service: Wrench };
export function Button({ children, variant = 'primary', className = '', busy = false, ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: 'primary' | 'secondary' | 'ghost'; busy?: boolean }) {
  return <button type="button" className={`button ${variant} ${className}`} {...props} disabled={busy || props.disabled} aria-busy={busy || undefined}><span className="button-content">{children}</span><span className="button-progress" aria-hidden="true">{busy && <span className="spinner" />}</span></button>;
}
const statusLabels: Record<Status, [string, string]> = {
  draft: ['Черновик', 'neutral'], interviewing: ['Уточнение условий', 'neutral'], generating: ['Проверяем договор', 'blue'], rejected: ['Нужны исправления', 'danger'], verified: ['Договор готов', 'green'], awaiting_approval: ['Ожидает одобрения', 'amber'], ready: ['Обе стороны подтвердили', 'green'], active: ['Активна', 'green'], disputed: ['Спор', 'danger'], completed: ['Завершена', 'blue'], cancelled: ['Отменена', 'neutral'], defaulted: ['Прекращена', 'amber'],
};
export function Badge({ status, label:override }: { status: Status; label?:string }) { const [label, tone] = statusLabels[status]; return <span className={`badge ${tone}`}>{status === 'active' && <span className="status-dot" />}{override||label}</span>; }
export function IconTile({ icon: Icon, tone = '' }: { icon: LucideIcon; tone?: string }) { return <span className={`icon-tile ${tone}`}><Icon size={24} strokeWidth={1.7} /></span>; }
export function Notice({ children, tone = 'green', icon: Icon = ShieldCheck }: { children: ReactNode; tone?: string; icon?: LucideIcon }) { return <div className={`notice ${tone}`}><Icon size={21} strokeWidth={1.8} /><div>{children}</div></div>; }
export function Stepper({ stage }: { stage: number }) {
  const current = stage < 3 ? 0 : stage === 3 ? 1 : 2;
  return <ol className="stepper" aria-label="Этапы сделки">{['Условия', 'Подписи', 'Выполнение'].map((label, i) => <li key={label} className={i < current ? 'done' : i === current ? 'current' : ''} aria-current={i === current ? 'step' : undefined}><span>{i < current ? <Check size={14} /> : i + 1}</span><b>{label}</b></li>)}</ol>;
}
export function PageHeading({ eyebrow, title, subtitle, children }: { eyebrow?: string; title: string; subtitle?: string; children?: ReactNode }) { return <div className="page-heading"><div>{eyebrow && <div className="eyebrow">{eyebrow}</div>}<h1>{title}</h1>{subtitle && <p>{subtitle}</p>}</div>{children}</div>; }
export function Loading({ label = 'Загружаем сделку…' }: { label?: string }) { return <div className="loading-state" role="status"><span className="spinner" />{label}</div>; }
export function ErrorState({ message, onRetry, onHome }: { message: string; onRetry: () => void; onHome: () => void }) { return <section className="panel empty-state"><IconTile icon={FileText} /><h2>Не удалось открыть данные</h2><p>{message}</p><div className="button-row"><Button onClick={onRetry}>Попробовать снова</Button><Button variant="secondary" onClick={onHome}>Мои сделки</Button></div></section>; }
export function Dialog({ title, open, onClose, children }: { title: string; open: boolean; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { const d = ref.current; if (open && !d?.open) d?.showModal(); else if (!open && d?.open) d.close(); }, [open]);
  return <dialog ref={ref} className="dialog" onCancel={onClose} onClick={e => { if (e.target === e.currentTarget) onClose(); }}><div className="dialog-head"><h2>{title}</h2><button className="icon-button" onClick={onClose} aria-label="Закрыть окно"><X size={20} /></button></div>{children}</dialog>;
}
export function Verified({ compact = false }: { compact?: boolean }) { return <div className={`verified ${compact ? 'compact' : ''}`}><CircleCheck size={compact ? 19 : 25} /><div><strong>Проверено верификатором</strong>{!compact && <small>Демонстрационный результат проверки</small>}</div></div>; }
export const featureIcons = { Clock3, CheckCheck, Sparkles };
