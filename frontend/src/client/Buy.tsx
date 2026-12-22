import { useState } from 'react'
import { call, money } from './api'
import type { Ctx } from './ClientApp'

export default function Buy({ t, st, set, cfg, renewCode, onDone }: Ctx & { renewCode: string; onDone: () => void }) {
  const [planId, setPlanId] = useState<number | null>(null)
  const [provider, setProvider] = useState('')
  const [phone, setPhone] = useState('')
  const [promo, setPromo] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  if (!cfg) return null
  if (!cfg.online_payment) return <div className="rounded-2xl bg-white p-6 text-center text-sm text-slate-600 shadow-sm">{t('no_online')}</div>
  const prov = cfg.providers.find((p) => p.name === provider) ?? cfg.providers[0]
  const plan = cfg.plans.find((p) => p.id === planId)
  const price = (p: (typeof cfg.plans)[number], cur: string) => (cur === 'USD' ? p.price_usd : p.price_htg)
  const pay = async () => {
    if (!plan || !prov || !st.routerId) return
    setBusy(true); setErr('')
    try {
      const r = await call<any>('/api/public/app/buy', { router_id: st.routerId, plan_id: plan.id, provider: prov.name, phone, promo, renew_code: renewCode })
      // la commande est gardée sur le téléphone : le code s'affichera au retour, même si la page se ferme
      set({ ...st, orders: [...st.orders, { order_id: r.order_id, token: r.token, router_id: st.routerId, created: Date.now(), renewal: !!renewCode }] })
      location.href = r.redirect_url
    } catch (e: any) { setErr(e.message); setBusy(false) }
  }
  return (
    <section className="space-y-4">
      {renewCode && <div className="flex items-center justify-between rounded-2xl bg-sky-50 p-3 text-sm text-sky-900">
        <span>{t('renewing')} <b className="font-mono">{renewCode}</b></span><button className="underline" onClick={onDone}>{t('cancel')}</button></div>}
      <h2 className="text-lg font-bold">{t('choose_plan')}</h2>
      <div className="space-y-2">{cfg.plans.map((p) => {
        const on = p.id === planId
        const pr = price(p, prov?.currency || cfg.currency)
        return (
          <button key={p.id} onClick={() => setPlanId(p.id)} disabled={pr <= 0}
            className={`flex w-full items-center gap-3 rounded-2xl border-2 bg-white p-4 text-left shadow-sm disabled:opacity-40 ${on ? '' : 'border-transparent'}`} style={on ? { borderColor: 'var(--p)' } : undefined}>
            <span className="h-10 w-1.5 rounded-full" style={{ background: p.color || 'var(--p)' }} />
            <span className="min-w-0 flex-1"><b>{p.name}</b><span className="block text-xs text-slate-500">{p.summary}</span></span>
            <b className="whitespace-nowrap">{money(pr, prov?.currency || cfg.currency)}</b>
          </button>)
      })}</div>
      {plan && <>
        <h2 className="pt-2 text-lg font-bold">{t('pay_with')}</h2>
        <div className="grid grid-cols-2 gap-2">{cfg.providers.map((p) => (
          <button key={p.name} onClick={() => setProvider(p.name)} className={`rounded-2xl border-2 bg-white p-3 text-sm font-semibold shadow-sm ${prov?.name === p.name ? '' : 'border-transparent'}`} style={prov?.name === p.name ? { borderColor: 'var(--p)' } : undefined}>
            {p.label}<span className="block text-xs font-normal text-slate-500">{p.currency}</span></button>))}</div>
        <input inputMode="tel" placeholder={t('phone')} value={phone} onChange={(e) => setPhone(e.target.value)} className="w-full rounded-xl border border-slate-200 bg-white px-3 py-3" />
        <input placeholder={t('promo')} value={promo} onChange={(e) => setPromo(e.target.value.toUpperCase())} className="w-full rounded-xl border border-slate-200 bg-white px-3 py-3 uppercase" />
        {err && <div className="rounded-xl bg-rose-50 px-3 py-2 text-sm text-rose-700">{err}</div>}
        <button onClick={pay} disabled={busy} className="w-full rounded-2xl py-4 text-lg font-bold text-white shadow disabled:opacity-60" style={{ background: 'var(--p)' }}>
          {busy ? '…' : `${t('pay')} ${money(price(plan, prov.currency), prov.currency)}`}</button>
      </>}
    </section>
  )
}
