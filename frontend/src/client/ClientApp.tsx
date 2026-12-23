import { useCallback, useEffect, useMemo, useState } from 'react'
import { call } from './api'
import { tr, type Key, type Lang } from './i18n'
import { addCode, load, save, type State } from './store'
import Codes from './Codes'
import Buy from './Buy'
import Help from './Help'

export type Config = {
  company: string; title: string; color: string; currency: string; support_whatsapp: string
  router: { id: number; name: string; site: string } | null
  plans: { id: number; name: string; summary: string; color: string; price_htg: number; price_usd: number; price_label: string }[]
  providers: { name: string; label: string; currency: string; manual: boolean }[]
  online_payment: boolean; push_public_key: string; expiry_warning_minutes: number; roaming?: boolean
}
export type Ctx = { t: (k: Key) => string; st: State; set: (s: State) => void; cfg: Config | null; reload: () => void }

type Tab = 'codes' | 'buy' | 'help'

export default function ClientApp() {
  const params = useMemo(() => new URLSearchParams(location.search), [])
  const [st, setSt] = useState<State>(() => {
    let s = load()
    const r = Number(params.get('r'))
    if (r) s = { ...s, routerId: r }
    const order = params.get('order'), tok = params.get('t')
    if (order && tok && !s.orders.some((o) => o.order_id === order)) {
      s = { ...s, orders: [...s.orders, { order_id: order, token: tok, router_id: r || s.routerId || 0, created: Date.now() }] }
    }
    return s
  })
  const set = useCallback((s: State) => { setSt(s); save(s) }, [])
  const [tab, setTab] = useState<Tab>(() => (params.get('tab') as Tab) || (params.get('renew') ? 'buy' : 'codes'))
  const [cfg, setCfg] = useState<Config | null>(null)
  const [err, setErr] = useState('')
  const [routers, setRouters] = useState<{ id: number; name: string; site: string }[] | null>(null)
  const t = tr(st.lang)

  useEffect(() => { save(st); if (params.has('order') || params.has('r')) history.replaceState(null, '', '/app/') }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const reload = useCallback(() => {
    call<Config>(`/api/public/app/config${st.routerId ? `?r=${st.routerId}` : ''}`).then((c) => { setCfg(c); setErr('') }, (e) => setErr(e.message))
  }, [st.routerId])
  useEffect(() => { reload() }, [reload])
  useEffect(() => {
    if (st.routerId) return
    call<{ id: number; name: string; site: string }[]>('/api/public/app/routers').then((r) => {
      setRouters(r)
      if (r.length === 1) set({ ...st, routerId: r[0].id })
    }, (e) => setErr(e.message))
  }, [st.routerId]) // eslint-disable-line react-hooks/exhaustive-deps

  // commandes en cours : le code arrive quand le paiement est confirmé
  useEffect(() => {
    if (!st.orders.length) return
    let alive = true
    const poll = async () => {
      let s = st
      let changed = false
      for (const o of st.orders) {
        try {
          const r = await call<any>(`/api/public/app/orders/${encodeURIComponent(o.order_id)}?t=${encodeURIComponent(o.token)}`)
          if (r.code) { s = addCode({ ...s, orders: s.orders.filter((x) => x.order_id !== o.order_id) }, { router_id: r.router_id, code: r.code, password: r.password }); changed = true; setTab('codes') }
          else if (r.status === 'failed' || r.status === 'cancelled' || Date.now() - o.created > 86400000) { s = { ...s, orders: s.orders.filter((x) => x.order_id !== o.order_id) }; changed = true }
        } catch { /* hors ligne : on réessaie */ }
      }
      if (alive && changed) set(s)
    }
    poll()
    const id = setInterval(poll, 5000)
    return () => { alive = false; clearInterval(id) }
  }, [st.orders]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { document.documentElement.lang = st.lang }, [st.lang])
  useEffect(() => {
    if (!cfg) return
    document.title = cfg.title
    document.querySelector('meta[name=theme-color]')?.setAttribute('content', cfg.color)
  }, [cfg])

  const ctx: Ctx = { t, st, set, cfg, reload }
  const color = cfg?.color || '#4f46e5'
  return (
    <div className="mx-auto flex min-h-full max-w-md flex-col" style={{ ['--p' as any]: color }}>
      <header className="sticky top-0 z-10 px-4 pb-3 pt-[max(env(safe-area-inset-top),12px)] text-white shadow-md" style={{ background: color }}>
        <div className="flex items-center justify-between gap-3">
          <div className="flex min-w-0 items-center gap-2">
            <img src="/icons/icon-192.png" alt="" className="h-9 w-9 rounded-xl bg-white/20" />
            <div className="min-w-0">
              <div className="truncate font-bold leading-tight">{cfg?.title || 'Wi-Fi'}</div>
              {cfg?.router && <button className="truncate text-xs text-white/80 underline-offset-2 hover:underline" onClick={() => set({ ...st, routerId: null })}>📍 {cfg.router.site || cfg.router.name} · {t('change')}</button>}
            </div>
          </div>
          <select aria-label="Lang" value={st.lang} onChange={(e) => set({ ...st, lang: e.target.value as Lang })}
            className="rounded-lg border-0 bg-white/20 px-2 py-1 text-sm text-white [&>option]:text-slate-900">
            <option value="ht">Kreyòl</option><option value="fr">Français</option><option value="en">English</option>
          </select>
        </div>
      </header>

      <main className="flex-1 p-4 pb-28">
        {err && <div className="mb-3 rounded-xl bg-rose-50 px-3 py-2 text-sm text-rose-700">{t('offline')} · {err} <button className="ml-2 underline" onClick={reload}>{t('refresh')}</button></div>}
        {!st.routerId && routers && routers.length > 1 ? (
          <section>
            <h2 className="mb-3 text-lg font-bold">{t('choose_place')}</h2>
            <div className="space-y-2">{routers.map((r) => (
              <button key={r.id} onClick={() => set({ ...st, routerId: r.id })} className="flex w-full items-center justify-between rounded-2xl border border-slate-200 bg-white p-4 text-left shadow-sm">
                <span><b>{r.site || r.name}</b>{r.site && <span className="block text-xs text-slate-500">{r.name}</span>}</span><span>›</span></button>))}</div>
          </section>
        ) : tab === 'codes' ? <Codes {...ctx} onBuy={() => setTab('buy')} onRenew={(c) => { history.replaceState(null, '', `/app/?renew=${encodeURIComponent(c)}`); setTab('buy') }} />
          : tab === 'buy' ? <Buy {...ctx} renewCode={new URLSearchParams(location.search).get('renew') || ''} onDone={() => { history.replaceState(null, '', '/app/'); setTab('codes') }} />
            : <Help {...ctx} />}
      </main>

      <nav className="fixed inset-x-0 bottom-0 z-10 border-t border-slate-200 bg-white/95 pb-[env(safe-area-inset-bottom)] backdrop-blur">
        <div className="mx-auto grid max-w-md grid-cols-3">
          {([['codes', '🎫', 'tab_codes'], ['buy', '🛒', 'tab_buy'], ['help', '❔', 'tab_help']] as const).map(([k, icon, label]) => (
            <button key={k} onClick={() => setTab(k)} className={`flex flex-col items-center gap-0.5 py-2.5 text-xs font-medium ${tab === k ? '' : 'text-slate-500'}`} style={tab === k ? { color } : undefined}>
              <span className="text-xl leading-none">{icon}</span>{t(label)}
            </button>))}
        </div>
      </nav>
    </div>
  )
}
