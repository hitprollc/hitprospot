import { useState, type ReactNode, type InputHTMLAttributes, type SelectHTMLAttributes, type ButtonHTMLAttributes } from 'react'
import { cx } from '../lib/cx'
import { ToastCtx } from '../lib/toast'



export function Card({ children, className, title, action }: { children: ReactNode; className?: string; title?: ReactNode; action?: ReactNode }) {
  return (
    <div className={cx('rounded-2xl border border-slate-200/70 bg-white shadow-card dark:border-slate-800 dark:bg-slate-900 dark:shadow-none', className)}>
      {(title || action) && (
        <div className="flex items-center justify-between gap-3 border-b border-slate-100 px-5 py-4 dark:border-slate-800">
          <h3 className="text-[15px] font-semibold tracking-tight text-slate-900 dark:text-slate-100">{title}</h3>
          {action}
        </div>
      )}
      <div className="p-5">{children}</div>
    </div>
  )
}

type BtnProps = ButtonHTMLAttributes<HTMLButtonElement> & { variant?: 'primary' | 'secondary' | 'ghost' | 'danger' | 'dangerGhost'; size?: 'sm' | 'md'; loading?: boolean }
export function Button({ variant = 'primary', size = 'md', loading, className, children, disabled, ...p }: BtnProps) {
  const v = {
    primary: 'bg-gradient-to-b from-brand-500 to-brand-600 text-white shadow-btn hover:from-brand-600 hover:to-brand-700',
    secondary: 'bg-white text-slate-700 border border-slate-200 shadow-[0_1px_2px_rgb(16_24_40/0.05)] hover:bg-slate-50 hover:border-slate-300 dark:bg-slate-800 dark:text-slate-200 dark:border-slate-700 dark:hover:bg-slate-700',
    ghost: 'text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800',
    danger: 'bg-rose-600 text-white hover:bg-rose-700',
    dangerGhost: 'text-rose-600 hover:bg-rose-50 dark:text-rose-400 dark:hover:bg-rose-500/10',
  }[variant]
  const s = size === 'sm' ? 'h-8 px-3 text-xs' : 'h-10 px-4 text-sm'
  return (
    <button {...p} disabled={disabled || loading} className={cx('inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-xl font-semibold transition focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-brand-500/20 active:translate-y-px disabled:pointer-events-none disabled:opacity-50', v, s, className)}>
      {loading && <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-t-transparent" />}
      {children}
    </button>
  )
}

export function Field({ label, hint, children, className }: { label: string; hint?: string; children: ReactNode; className?: string }) {
  return (
    <label className={cx('block', className)}>
      <span className="mb-1.5 block text-xs font-semibold text-slate-700 dark:text-slate-300">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-[11px] text-slate-400">{hint}</span>}
    </label>
  )
}

const inputCls = 'min-h-10 rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm shadow-[0_1px_2px_rgb(16_24_40/0.04)] outline-none transition placeholder:text-slate-400 hover:border-slate-300 focus:border-brand-500 focus:ring-4 focus:ring-brand-500/15 dark:border-slate-700 dark:bg-slate-800/60 dark:hover:border-slate-600'
const withWidth = (c?: string) => cx(inputCls, !/(^|\s)(w-|max-w-)/.test(c || '') && 'w-full', /(^|\s)max-w-/.test(c || '') && 'w-full', c)
export const Input = (p: InputHTMLAttributes<HTMLInputElement>) => <input {...p} className={withWidth(p.className)} />
export const Select = (p: SelectHTMLAttributes<HTMLSelectElement>) => <select {...p} className={withWidth(p.className)} />
export const Textarea = (p: React.TextareaHTMLAttributes<HTMLTextAreaElement>) => <textarea {...p} className={withWidth(p.className)} />

export function Toggle({ checked, onChange, label }: { checked: boolean; onChange: (v: boolean) => void; label: string }) {
  return (
    <label className="flex cursor-pointer items-center gap-3 text-sm">
      <button type="button" role="switch" aria-checked={checked} onClick={() => onChange(!checked)}
        className={cx('relative h-6 w-11 shrink-0 rounded-full transition', checked ? 'bg-brand-600 shadow-[inset_0_0_0_1px_rgb(0_0_0/0.05)]' : 'bg-slate-200 dark:bg-slate-700')}>
        <span className={cx('absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition', checked ? 'left-[22px]' : 'left-0.5')} />
      </button>
      <span>{label}</span>
    </label>
  )
}

const BADGE = {
  green: 'bg-emerald-50 text-emerald-700 ring-emerald-600/20 dark:bg-emerald-500/10 dark:text-emerald-300',
  gray: 'bg-slate-100 text-slate-600 ring-slate-500/20 dark:bg-slate-800 dark:text-slate-300',
  red: 'bg-rose-50 text-rose-700 ring-rose-600/20 dark:bg-rose-500/10 dark:text-rose-300',
  amber: 'bg-amber-50 text-amber-700 ring-amber-600/20 dark:bg-amber-500/10 dark:text-amber-300',
  blue: 'bg-brand-50 text-brand-700 ring-brand-600/20 dark:bg-brand-500/10 dark:text-brand-200',
  gold: 'bg-gold-200/40 text-gold-600 ring-gold-500/30 dark:bg-gold-500/10 dark:text-gold-300',
}
export function Badge({ color = 'gray', children }: { color?: keyof typeof BADGE; children: ReactNode }) {
  return <span className={cx('inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold ring-1 ring-inset', BADGE[color])}>{children}</span>
}

export function Dot({ on }: { on: boolean }) {
  return <span className={cx('inline-block h-2 w-2 rounded-full', on ? 'bg-emerald-500 shadow-[0_0_0_3px] shadow-emerald-500/20' : 'bg-slate-400')} />
}

export function Modal({ open, onClose, title, children, wide }: { open: boolean; onClose: () => void; title: string; children: ReactNode; wide?: boolean }) {
  if (!open) return null
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-slate-950/55 p-0 backdrop-blur-sm sm:items-center sm:p-4" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={cx('max-h-[92vh] w-full overflow-y-auto rounded-t-2xl bg-white shadow-pop ring-1 ring-slate-900/5 sm:rounded-2xl dark:bg-slate-900 dark:ring-white/10', wide ? 'sm:max-w-3xl' : 'sm:max-w-lg')}>
        <div className="sticky top-0 z-10 flex items-center justify-between border-b border-slate-100 bg-white px-5 py-4 dark:border-slate-800 dark:bg-slate-900">
          <h2 className="text-base font-semibold tracking-tight">{title}</h2>
          <button onClick={onClose} className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800" aria-label="close">✕</button>
        </div>
        <div className="p-5">{children}</div>
      </div>
    </div>
  )
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-7 flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
      <div>
        <h1 className="text-[26px] font-semibold leading-tight tracking-tight text-slate-950 dark:text-white">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  )
}

export function Table({ head, children, empty }: { head: ReactNode[]; children: ReactNode; empty?: boolean }) {
  return (
    <div className="overflow-x-auto rounded-2xl border border-slate-200/70 bg-white shadow-card dark:border-slate-800 dark:bg-slate-900 dark:shadow-none">
      <table className="w-full text-left text-sm">
        <thead className="border-b border-slate-200/70 bg-slate-50/80 text-[11px] uppercase tracking-[0.06em] text-slate-500 dark:border-slate-800 dark:bg-slate-800/40 dark:text-slate-400">
          <tr>{head.map((h, i) => <th key={i} className="whitespace-nowrap px-4 py-3 font-semibold">{h}</th>)}</tr>
        </thead>
        <tbody className="divide-y divide-slate-100 dark:divide-slate-800 [&>tr]:transition-colors [&>tr:hover]:bg-slate-50/70 dark:[&>tr:hover]:bg-slate-800/40">{children}</tbody>
      </table>
      {empty && <div className="p-10 text-center text-sm text-slate-400">∅</div>}
    </div>
  )
}
export const Td = ({ children, className }: { children?: ReactNode; className?: string }) => <td className={cx('whitespace-nowrap px-4 py-3', className)}>{children}</td>

const TONES = {
  brand: 'bg-brand-50 text-brand-600 ring-brand-600/10 dark:bg-brand-500/15 dark:text-brand-300',
  green: 'bg-emerald-50 text-emerald-600 ring-emerald-600/10 dark:bg-emerald-500/15 dark:text-emerald-300',
  sky: 'bg-sky-50 text-sky-600 ring-sky-600/10 dark:bg-sky-500/15 dark:text-sky-300',
  gold: 'bg-gold-200/50 text-gold-600 ring-gold-600/15 dark:bg-gold-500/15 dark:text-gold-300',
}
/** Indicateur. `hero` : carte mise en avant (dégradé de la marque), une seule par page. */
export function Stat({ label, value, sub, icon, tone = 'brand', hero }: { label: string; value: ReactNode; sub?: ReactNode; icon?: ReactNode; tone?: keyof typeof TONES; hero?: boolean }) {
  if (hero) return (
    <div className="relative overflow-hidden rounded-2xl bg-gradient-to-br from-brand-600 via-brand-700 to-brand-950 p-5 text-white shadow-[0_10px_30px_-12px_rgb(97_65_232/0.6)]">
      <div className="pointer-events-none absolute -right-10 -top-12 h-40 w-40 rounded-full bg-white/10 blur-2xl" />
      <div className="pointer-events-none absolute -bottom-16 left-10 h-32 w-32 rounded-full bg-gold-400/20 blur-2xl" />
      <div className="relative flex items-center justify-between text-xs font-medium text-white/75">{label}{icon && <span className="grid h-9 w-9 place-items-center rounded-xl bg-white/15 text-white ring-1 ring-white/20">{icon}</span>}</div>
      <div className="tabular relative mt-3 text-[28px] font-semibold leading-none tracking-tight">{value}</div>
      {sub && <div className="relative mt-2 text-xs text-white/70">{sub}</div>}
    </div>
  )
  return (
    <div className="rounded-2xl border border-slate-200/70 bg-white p-5 shadow-card dark:border-slate-800 dark:bg-slate-900 dark:shadow-none">
      <div className="flex items-center justify-between text-xs font-medium text-slate-500 dark:text-slate-400">{label}{icon && <span className={cx('grid h-9 w-9 place-items-center rounded-xl ring-1 ring-inset', TONES[tone])}>{icon}</span>}</div>
      <div className="tabular mt-3 text-[28px] font-semibold leading-none tracking-tight text-slate-950 dark:text-white">{value}</div>
      {sub && <div className="mt-2 text-xs text-slate-500 dark:text-slate-400">{sub}</div>}
    </div>
  )
}

// --- Toasts -------------------------------------------------------------
type Toast = { id: number; text: string; kind: 'ok' | 'err' }
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([])
  const push = (text: string, kind: 'ok' | 'err' = 'ok') => {
    const id = Date.now() + Math.random()
    setItems((x) => [...x, { id, text, kind }])
    setTimeout(() => setItems((x) => x.filter((t) => t.id !== id)), 4500)
  }
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="no-print fixed bottom-4 right-4 z-[60] flex max-w-sm flex-col gap-2">
        {items.map((t) => (
          <div key={t.id} className={cx('rounded-xl px-4 py-3 text-sm font-medium text-white shadow-pop ring-1 ring-white/10', t.kind === 'ok' ? 'bg-slate-900' : 'bg-rose-600')}>{t.text}</div>
        ))}
      </div>
    </ToastCtx.Provider>
  )
}
