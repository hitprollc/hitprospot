import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useI18n } from '../lib/i18nContext'
import { useFetch } from '../lib/useFetch'
import { money } from '../lib/format'
import { Badge, Card, Dot, PageHeader, Stat } from '../components/ui'
import { Icon } from '../components/icons'

type Dash = {
  revenue: Record<'today' | 'week' | 'period', { htg: number; usd: number; count: number }>
  series: { date: string; htg: number; usd: number; count: number }[]
  top_plans: { plan_id: number; name: string; color: string; htg: number; count: number }[]
  vouchers: Record<string, number>
  routers: { total: number; online: number; items: { id: number; name: string; online: boolean; driver: string; active: number; cpu: number | null }[] }
  active_sessions: number
}

function RevenueChart({ series, currency }: { series: Dash['series']; currency: 'HTG' | 'USD' }) {
  const { lang, t } = useI18n()
  const [hover, setHover] = useState<number | null>(null)
  const key = currency === 'USD' ? 'usd' : 'htg'
  const max = Math.max(1, ...series.map((s) => s[key]))
  const ticks = [1, 0.5, 0]
  return (
    <div className="relative">
      <div className="flex h-56 gap-3">
        <div className="flex w-14 flex-col justify-between text-right text-[10px] text-slate-400">
          {ticks.map((f) => <span key={f}>{money(max * f, currency, lang)}</span>)}
        </div>
        <div className="relative flex-1">
          {ticks.map((f) => <div key={f} className={`absolute inset-x-0 border-t ${f ? 'border-dashed border-slate-200/80' : 'border-slate-200'} dark:border-slate-800`} style={{ bottom: `${f * 100}%` }} />)}
          <div className="absolute inset-0 flex items-end gap-[2px]">
            {series.map((s, i) => (
              <div key={s.date} className="flex h-full flex-1 cursor-default items-end" onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
                 <div className="w-full rounded-t-[5px] bg-gradient-to-t from-brand-600 to-brand-400 transition-opacity dark:from-brand-500 dark:to-brand-300" style={{ height: `${(s[key] / max) * 100}%`, minHeight: s[key] ? 2 : 0, opacity: hover === null || hover === i ? 1 : 0.45 }} />
              </div>
            ))}
          </div>
          {hover !== null && (
            <div className="pointer-events-none absolute -top-2 z-10 -translate-x-1/2 -translate-y-full rounded-lg bg-slate-950 px-3 py-2 text-xs text-white shadow-pop ring-1 ring-white/10"
              style={{ left: `${((hover + 0.5) / series.length) * 100}%` }}>
              <div className="font-medium">{new Date(series[hover].date + 'T12:00').toLocaleDateString(lang === 'en' ? 'en-US' : 'fr-FR', { weekday: 'short', day: 'numeric', month: 'short' })}</div>
              <div>{money(series[hover][key], currency, lang)} · {series[hover].count} {t('sold')}</div>
            </div>
          )}
        </div>
      </div>
      <div className="ml-[68px] mt-2 flex justify-between text-[10px] text-slate-400">
        <span>{series[0]?.date.slice(5)}</span><span>{series[Math.floor(series.length / 2)]?.date.slice(5)}</span><span>{series[series.length - 1]?.date.slice(5)}</span>
      </div>
    </div>
  )
}

export default function Dashboard() {
  const { t, currency, lang } = useI18n()
  const { data } = useFetch<Dash>('/api/dashboard', [], 30000)
  if (!data) return <div className="animate-pulse text-slate-400">…</div>
  const r = data.revenue
  const k = currency === 'USD' ? 'usd' : 'htg'
  const topMax = Math.max(1, ...data.top_plans.map((p) => p.htg))
  return (
    <>
      <PageHeader title={t('dashboard')} />
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Stat hero label={t('revenue_month')} value={money(r.period[k], currency, lang)} sub={`${t('revenue_week')} : ${money(r.week[k], currency, lang)}`} icon={<Icon name="sales" className="h-4 w-4" />} />
        <Stat tone="gold" label={t('revenue_today')} value={money(r.today[k], currency, lang)} sub={`${r.today.count} ${t('sold')}`} icon={<Icon name="report" className="h-4 w-4" />} />
        <Stat tone="sky" label={t('online_clients')} value={data.active_sessions} icon={<Icon name="wifi" className="h-4 w-4" />} sub={<Link to="/sessions" className="font-medium text-brand-600 hover:text-brand-700 dark:text-brand-300">{t('sessions')} →</Link>} />
        <Stat tone="green" label={t('routers_online')} value={`${data.routers.online} / ${data.routers.total}`} icon={<Icon name="router" className="h-4 w-4" />} />
      </div>
      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <Card title={t('revenue_per_day')} className="lg:col-span-2"><RevenueChart series={data.series} currency={currency} /></Card>
        <Card title={t('top_plans')}>
          <div className="space-y-3">
            {data.top_plans.length === 0 && <div className="text-sm text-slate-400">{t('no_data')}</div>}
            {data.top_plans.map((p) => (
              <div key={p.plan_id}>
                <div className="mb-1 flex justify-between text-sm"><span className="flex items-center gap-2"><span className="h-2.5 w-2.5 rounded-full" style={{ background: p.color }} />{p.name}</span><span className="tabular text-slate-500">{p.count} · <span className="font-medium text-slate-700 dark:text-slate-300">{money(p.htg, 'HTG', lang)}</span></span></div>
                <div className="h-1.5 rounded-full bg-slate-100 dark:bg-slate-800"><div className="h-1.5 rounded-full" style={{ width: `${(p.htg / topMax) * 100}%`, background: p.color }} /></div>
              </div>
            ))}
          </div>
        </Card>
      </div>
      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <Card title={t('stock')}>
          <div className="grid grid-cols-2 gap-3">
            {(['new', 'active', 'expired', 'disabled'] as const).map((s) => (
              <Link to={`/vouchers?status=${s}`} key={s} className="group rounded-xl border border-slate-200/70 p-3.5 transition hover:border-brand-200 hover:bg-brand-50/40 dark:border-slate-800 dark:hover:border-brand-500/30 dark:hover:bg-brand-500/5">
                <div className="flex items-center gap-1.5 text-xs text-slate-500"><span className={`h-1.5 w-1.5 rounded-full ${{ new: 'bg-sky-500', active: 'bg-emerald-500', expired: 'bg-slate-400', disabled: 'bg-amber-500' }[s]}`} />{t('st_' + s)}</div>
                <div className="tabular mt-1 text-xl font-semibold tracking-tight">{data.vouchers[s] || 0}</div>
              </Link>
            ))}
          </div>
        </Card>
        {data.routers.items.length > 0 && (
          <Card title={t('routers')} className="lg:col-span-2">
            <div className="divide-y divide-slate-100 dark:divide-slate-800">
              {data.routers.items.map((x) => (
                <div key={x.id} className="flex items-center justify-between py-2.5 text-sm">
                  <span className="flex items-center gap-2.5"><Dot on={x.online} />{x.name}{x.driver === 'demo' && <Badge color="amber">démo</Badge>}</span>
                  <span className="text-slate-500">{x.active} {t('online_clients').toLowerCase()}{x.cpu != null && ` · CPU ${x.cpu}%`}</span>
                </div>
              ))}
            </div>
          </Card>
        )}
      </div>
    </>
  )
}
