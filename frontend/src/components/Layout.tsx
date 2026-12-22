import { useEffect, useState } from 'react'
import { NavLink, Outlet } from 'react-router-dom'
import { useAuth } from '../lib/authContext'
import { useI18n, type Lang } from '../lib/i18nContext'
import { useFetch } from '../lib/useFetch'
import { Icon } from './icons'
import { cx } from '../lib/cx'
import OfflineBanner from './OfflineBanner'

const NAV: { to: string; key: string; icon: string; roles?: string[] }[] = [
  { to: '/', key: 'dashboard', icon: 'dashboard' },
  { to: '/shop', key: 'my_shop', icon: 'reseller', roles: ['reseller'] },
  { to: '/sessions', key: 'sessions', icon: 'wifi', roles: ['admin', 'operator'] },
  { to: '/vouchers', key: 'vouchers', icon: 'voucher' },
  { to: '/batches', key: 'batches', icon: 'print' },
  { to: '/plans', key: 'plans', icon: 'plan', roles: ['admin', 'operator'] },
  { to: '/routers', key: 'routers', icon: 'router', roles: ['admin', 'operator'] },
  { to: '/wan', key: 'wan', icon: 'satellite', roles: ['admin', 'operator'] },
  { to: '/bandwidth', key: 'bandwidth', icon: 'gauge', roles: ['admin', 'operator'] },
  { to: '/sites', key: 'sites', icon: 'site', roles: ['admin', 'operator'] },
  { to: '/sales', key: 'sales', icon: 'sales' },
  { to: '/reports', key: 'reports', icon: 'report', roles: ['admin', 'operator'] },
  { to: '/resellers', key: 'resellers', icon: 'reseller', roles: ['admin', 'operator'] },
  { to: '/payments', key: 'payments', icon: 'pay', roles: ['admin', 'operator'] },
  { to: '/promos', key: 'promos', icon: 'tag', roles: ['admin', 'operator'] },
  { to: '/portal', key: 'portal', icon: 'portal', roles: ['admin'] },
  { to: '/integrations', key: 'integrations', icon: 'plug', roles: ['admin'] },
  { to: '/users', key: 'users', icon: 'users', roles: ['admin'] },
  { to: '/backups', key: 'backups', icon: 'shield', roles: ['admin'] },
  { to: '/settings', key: 'settings', icon: 'settings' },
]

export default function Layout() {
  const { user, logout } = useAuth()
  const { t, lang, setLang, currency, setCurrency } = useI18n()
  const [open, setOpen] = useState(false)
  const [dark, setDark] = useState(() => localStorage.getItem('hps_dark') === '1')
  const { data: settings } = useFetch<any>('/api/settings')
  useEffect(() => { document.documentElement.classList.toggle('dark', dark); localStorage.setItem('hps_dark', dark ? '1' : '0') }, [dark])

  const nav = NAV.filter((n) => !n.roles || n.roles.includes(user!.role))
  return (
    <div className="flex min-h-full">
      <aside className={cx('no-print fixed inset-y-0 left-0 z-40 w-64 transform border-r border-slate-200/80 bg-white transition lg:static lg:translate-x-0 dark:border-slate-800 dark:bg-slate-900', open ? 'translate-x-0' : '-translate-x-full')}>
        <div className="flex h-16 items-center gap-3 px-5">
          <img src="/favicon.svg" className="h-9 w-9" alt="" />
          <div>
            <div className="font-bold tracking-tight">HitProSpot</div>
            <div className="text-[11px] text-slate-400">{settings?.company?.name !== 'HitProSpot' ? settings?.company?.name : 'Wi-Fi Manager'}</div>
          </div>
        </div>
        <nav className="space-y-0.5 px-3 py-2">
          {nav.map((n) => (
            <NavLink key={n.to} to={n.to} end={n.to === '/'} onClick={() => setOpen(false)}
              className={({ isActive }) => cx('flex items-center gap-3 rounded-xl px-3 py-2 text-sm font-medium transition',
                isActive ? 'bg-brand-50 text-brand-700 dark:bg-brand-500/10 dark:text-brand-100' : 'text-slate-600 hover:bg-slate-50 dark:text-slate-400 dark:hover:bg-slate-800')}>
              <Icon name={n.icon} className="h-[18px] w-[18px]" />{t(n.key)}
            </NavLink>
          ))}
        </nav>
      </aside>
      {open && <div className="fixed inset-0 z-30 bg-slate-900/40 lg:hidden" onClick={() => setOpen(false)} />}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="no-print sticky top-0 z-20 flex h-16 items-center gap-3 border-b border-slate-200/80 bg-white/80 px-4 backdrop-blur lg:px-8 dark:border-slate-800 dark:bg-slate-900/80">
          <button className="rounded-lg p-2 hover:bg-slate-100 lg:hidden dark:hover:bg-slate-800" onClick={() => setOpen(true)} aria-label="menu"><Icon name="menu" /></button>
          <div className="flex-1" />
          <div className="flex rounded-xl border border-slate-200 p-0.5 text-xs dark:border-slate-700">
            {(['HTG', 'USD'] as const).map((c) => (
              <button key={c} onClick={() => setCurrency(c)} className={cx('rounded-lg px-2.5 py-1 font-medium', currency === c ? 'bg-brand-600 text-white' : 'text-slate-500')}>{c}</button>
            ))}
          </div>
          <select value={lang} onChange={(e) => setLang(e.target.value as Lang)} className="rounded-xl border border-slate-200 bg-transparent px-2 py-1.5 text-xs dark:border-slate-700">
            <option value="fr">Français</option><option value="ht">Kreyòl</option><option value="en">English</option>
          </select>
          <button onClick={() => setDark(!dark)} className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800" aria-label="theme"><Icon name="moon" className="h-4 w-4" /></button>
          <div className="hidden text-right text-xs sm:block">
            <div className="font-medium">{user?.full_name || user?.email}</div>
            <div className="text-slate-400">{t('role_' + user?.role)}</div>
          </div>
          <button onClick={logout} className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800" title={t('logout')}><Icon name="logout" className="h-4 w-4" /></button>
        </header>
        <OfflineBanner />
        {settings?.system?.demo_mode && (
          <div className="no-print bg-gradient-to-r from-amber-400 to-orange-400 px-4 py-1.5 text-center text-xs font-medium text-amber-950">{t('demo_banner')}</div>
        )}
        <main className="print-area mx-auto w-full max-w-7xl flex-1 p-4 lg:p-8"><Outlet /></main>
      </div>
    </div>
  )
}
