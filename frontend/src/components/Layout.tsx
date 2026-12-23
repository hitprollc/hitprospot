import { useEffect, useState } from 'react'
import { NavLink, Outlet } from 'react-router-dom'
import { useAuth } from '../lib/authContext'
import { useI18n, type Lang } from '../lib/i18nContext'
import { useFetch } from '../lib/useFetch'
import { Icon } from './icons'
import { cx } from '../lib/cx'
import OfflineBanner from './OfflineBanner'

type NavItem = { to: string; key: string; icon: string; roles?: string[] }
const NAV: { group: string; items: NavItem[] }[] = [
  { group: 'nav_overview', items: [
    { to: '/', key: 'dashboard', icon: 'dashboard' },
    { to: '/shop', key: 'my_shop', icon: 'reseller', roles: ['reseller'] },
    { to: '/sessions', key: 'sessions', icon: 'wifi', roles: ['admin', 'operator'] },
  ] },
  { group: 'nav_sales', items: [
    { to: '/vouchers', key: 'vouchers', icon: 'voucher' },
    { to: '/batches', key: 'batches', icon: 'print' },
    { to: '/plans', key: 'plans', icon: 'plan', roles: ['admin', 'operator'] },
    { to: '/sales', key: 'sales', icon: 'sales' },
    { to: '/reports', key: 'reports', icon: 'report', roles: ['admin', 'operator'] },
    { to: '/resellers', key: 'resellers', icon: 'reseller', roles: ['admin', 'operator'] },
    { to: '/payments', key: 'payments', icon: 'pay', roles: ['admin', 'operator'] },
    { to: '/promos', key: 'promos', icon: 'tag', roles: ['admin', 'operator'] },
  ] },
  { group: 'nav_network', items: [
    { to: '/routers', key: 'routers', icon: 'router', roles: ['admin', 'operator'] },
    { to: '/wan', key: 'wan', icon: 'satellite', roles: ['admin', 'operator'] },
    { to: '/bandwidth', key: 'bandwidth', icon: 'gauge', roles: ['admin', 'operator'] },
    { to: '/sites', key: 'sites', icon: 'site', roles: ['admin', 'operator'] },
    { to: '/portal', key: 'portal', icon: 'portal', roles: ['admin'] },
  ] },
  { group: 'nav_system', items: [
    { to: '/integrations', key: 'integrations', icon: 'plug', roles: ['admin'] },
    { to: '/users', key: 'users', icon: 'users', roles: ['admin'] },
    { to: '/backups', key: 'backups', icon: 'shield', roles: ['admin'] },
    { to: '/settings', key: 'settings', icon: 'settings' },
  ] },
]

export default function Layout() {
  const { user, logout } = useAuth()
  const { t, lang, setLang, currency, setCurrency } = useI18n()
  const [open, setOpen] = useState(false)
  const [today] = useState(() => new Date())
  const [dark, setDark] = useState(() => localStorage.getItem('hps_dark') === '1')
  const { data: settings } = useFetch<any>('/api/settings')
  useEffect(() => { document.documentElement.classList.toggle('dark', dark); localStorage.setItem('hps_dark', dark ? '1' : '0') }, [dark])

  const groups = NAV.map((g) => ({ ...g, items: g.items.filter((n) => !n.roles || n.roles.includes(user!.role)) })).filter((g) => g.items.length)
  const name = user?.full_name || user?.email || ''
  const initials = name.split(/[\s@.]+/).filter(Boolean).slice(0, 2).map((w) => w[0]!.toUpperCase()).join('')
  const company = settings?.company?.name && settings.company.name !== 'HitProSpot' ? settings.company.name : 'Wi-Fi Manager'
  return (
    <div className="flex min-h-full">
      <aside className={cx('no-print fixed inset-y-0 left-0 z-40 flex w-64 transform flex-col bg-slate-950 text-slate-400 transition lg:sticky lg:top-0 lg:h-screen lg:translate-x-0', open ? 'translate-x-0' : '-translate-x-full')}>
        <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(120%_60%_at_0%_0%,rgb(116_89_245/0.22),transparent_60%),radial-gradient(80%_40%_at_100%_100%,rgb(212_166_42/0.08),transparent_60%)]" />
        <div className="relative flex h-16 shrink-0 items-center gap-3 border-b border-white/[0.06] px-5">
          <img src="/favicon.svg" className="h-9 w-9 rounded-xl shadow-[0_6px_18px_-6px_rgb(116_89_245/0.8)]" alt="" />
          <div className="min-w-0">
            <div className="font-semibold tracking-tight text-white">HitProSpot</div>
            <div className="truncate text-[11px] text-gold-300/80">{company}</div>
          </div>
        </div>
        <nav className="relative flex-1 space-y-5 overflow-y-auto px-3 py-4">
          {groups.map((g) => (
            <div key={g.group}>
              <div className="mb-1.5 px-3 text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-500">{t(g.group)}</div>
              <div className="space-y-0.5">
                {g.items.map((n) => (
                  <NavLink key={n.to} to={n.to} end={n.to === '/'} onClick={() => setOpen(false)}
                    className={({ isActive }) => cx('group relative flex items-center gap-3 rounded-xl px-3 py-2 text-[13.5px] font-medium transition',
                      isActive ? 'bg-white/[0.08] text-white shadow-[inset_0_1px_0_rgb(255_255_255/0.06)]' : 'hover:bg-white/[0.04] hover:text-slate-100')}>
                    {({ isActive }) => <>
                      {isActive && <span className="absolute inset-y-2 -left-3 w-1 rounded-r-full bg-gradient-to-b from-brand-400 to-brand-600" />}
                      <Icon name={n.icon} className={cx('h-[18px] w-[18px] transition', isActive ? 'text-brand-300' : 'text-slate-500 group-hover:text-slate-300')} />{t(n.key)}
                    </>}
                  </NavLink>
                ))}
              </div>
            </div>
          ))}
        </nav>
        <div className="relative flex shrink-0 items-center gap-3 border-t border-white/[0.06] px-4 py-3">
          <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-gradient-to-br from-gold-300 to-gold-500 text-xs font-bold text-slate-950">{initials}</span>
          <div className="min-w-0 flex-1 text-xs">
            <div className="truncate font-medium text-slate-100">{name}</div>
            <div className="text-slate-500">{t('role_' + user?.role)}</div>
          </div>
          <button onClick={logout} className="rounded-lg p-2 text-slate-500 hover:bg-white/5 hover:text-slate-200" title={t('logout')}><Icon name="logout" className="h-4 w-4" /></button>
        </div>
      </aside>
      {open && <div className="fixed inset-0 z-30 bg-slate-950/50 backdrop-blur-sm lg:hidden" onClick={() => setOpen(false)} />}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="no-print sticky top-0 z-20 flex h-16 items-center gap-2 border-b border-slate-200/70 bg-white/75 px-4 backdrop-blur-xl sm:gap-3 lg:px-8 dark:border-slate-800 dark:bg-slate-950/70">
          <button className="rounded-lg p-2 hover:bg-slate-100 lg:hidden dark:hover:bg-slate-800" onClick={() => setOpen(true)} aria-label="menu"><Icon name="menu" /></button>
          <img src="/favicon.svg" className="h-7 w-7 rounded-lg lg:hidden" alt="" />
          <div className="hidden text-sm text-slate-500 lg:block dark:text-slate-400">{today.toLocaleDateString(lang === 'en' ? 'en-US' : 'fr-FR', { weekday: 'long', day: 'numeric', month: 'long' })}</div>
          <div className="flex-1" />
          <div className="flex rounded-xl bg-slate-100 p-1 text-xs dark:bg-slate-800">
            {(['HTG', 'USD'] as const).map((c) => (
              <button key={c} onClick={() => setCurrency(c)} className={cx('rounded-lg px-2.5 py-1 font-semibold transition', currency === c ? 'bg-white text-slate-900 shadow-[0_1px_3px_rgb(16_24_40/0.12)] dark:bg-slate-700 dark:text-white' : 'text-slate-500 hover:text-slate-700 dark:hover:text-slate-300')}>{c}</button>
            ))}
          </div>
          <select value={lang} onChange={(e) => setLang(e.target.value as Lang)} className="h-8 rounded-xl border border-slate-200 bg-white px-2 text-xs font-medium dark:border-slate-700 dark:bg-slate-900">
            <option value="fr">Français</option><option value="ht">Kreyòl</option><option value="en">English</option>
          </select>
          <button onClick={() => setDark(!dark)} className="grid h-8 w-8 place-items-center rounded-xl border border-slate-200 text-slate-500 hover:bg-slate-50 dark:border-slate-700 dark:hover:bg-slate-800" aria-label="theme"><Icon name="moon" className="h-4 w-4" /></button>
        </header>
        <OfflineBanner />
        {settings?.system?.demo_mode && (
          <div className="no-print flex items-center justify-center gap-2 border-b border-gold-300/50 bg-gold-200/30 px-4 py-1.5 text-center text-xs font-medium text-gold-600 dark:border-gold-500/20 dark:bg-gold-500/10 dark:text-gold-300"><span className="h-1.5 w-1.5 rounded-full bg-gold-500" />{t('demo_banner')}</div>
        )}
        <main className="print-area mx-auto w-full max-w-7xl flex-1 p-4 lg:p-8"><Outlet /></main>
      </div>
    </div>
  )
}
