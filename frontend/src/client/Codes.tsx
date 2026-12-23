import { useCallback, useEffect, useState } from 'react'
import { call, fmtBytes, fmtDuration, vapidKey } from './api'
import type { Ctx } from './ClientApp'
import { addCode } from './store'

type Status = {
  code: string; router_id: number; status: string; plan?: { name: string; summary: string } | null
  seconds_left?: number | null; started?: boolean; bytes_left?: number | null; bytes_used?: number
  renewable?: boolean; usable?: boolean; login_url?: string
}

const COLORS: Record<string, string> = { new: 'bg-sky-100 text-sky-800', active: 'bg-emerald-100 text-emerald-800', expired: 'bg-slate-200 text-slate-700', disabled: 'bg-amber-100 text-amber-800', unknown: 'bg-rose-100 text-rose-800' }

export default function Codes({ t, st, set, cfg, onBuy, onRenew }: Ctx & { onBuy: () => void; onRenew: (code: string) => void }) {
  const [status, setStatus] = useState<Record<string, Status>>({})
  const [form, setForm] = useState({ code: '', password: '' })
  const [adding, setAdding] = useState(false)
  const [msg, setMsg] = useState('')
  const [now, setNow] = useState(() => Date.now())
  const [fetchedAt, setFetchedAt] = useState(() => Date.now())
  const key = (r: number, c: string) => `${r}:${c}`
  const elsewhere = (s?: Status) => !!(cfg?.roaming && st.routerId && s && s.usable && s.router_id !== st.routerId)

  const refresh = useCallback(async () => {
    if (!st.codes.length) return
    try {
      const rows = await call<Status[]>('/api/public/app/codes/status', { codes: st.codes.map((c) => ({ router_id: c.router_id, code: c.code, password: c.password })) })
      const m: Record<string, Status> = {}
      let moved = false
      const codes = st.codes.map((c, i) => {
        const r = rows[i]
        if (!r) return c
        if (r.status !== 'unknown' && r.router_id !== c.router_id) { moved = true; m[key(r.router_id, c.code)] = r; return { ...c, router_id: r.router_id } }
        m[key(c.router_id, c.code)] = r
        return c
      })
      setStatus(m); setFetchedAt(Date.now()); setMsg('')
      if (moved) set({ ...st, codes }) // code transféré sur un autre site depuis
    } catch (e: any) { setMsg(e.message) }
  }, [st, set])
  useEffect(() => {
    const first = setTimeout(refresh, 0) // l'état est mis à jour dans le rappel de la requête
    const id = setInterval(() => { if (document.visibilityState === 'visible') refresh() }, 60000)
    const tick = setInterval(() => setNow(Date.now()), 15000)
    return () => { clearTimeout(first); clearInterval(id); clearInterval(tick) }
  }, [refresh])

  const add = () => {
    const code = form.code.replace(/\s+/g, '')
    if (!st.routerId || code.length < 3) return
    set(addCode(st, { router_id: st.routerId, code, password: form.password.trim() || code }))
    setForm({ code: '', password: '' }); setAdding(false)
  }

  // alertes : abonnement Web Push et liste des codes suivis
  const syncPush = useCallback(async (codes = st.codes) => {
    const reg = await navigator.serviceWorker?.getRegistration('/app/')
    if (!reg || !cfg?.push_public_key) return null
    let sub = await reg.pushManager.getSubscription()
    if (!sub) sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: vapidKey(cfg.push_public_key) })
    const j = sub.toJSON()
    await call('/api/public/app/push', { subscription: { endpoint: j.endpoint, keys: j.keys }, lang: st.lang, codes: codes.map((c) => ({ router_id: c.router_id, code: c.code, password: c.password })) })
    return sub
  }, [cfg, st.codes, st.lang])
  useEffect(() => { if (st.notify && Notification?.permission === 'granted') syncPush().catch(() => undefined) }, [st.codes, st.notify]) // eslint-disable-line react-hooks/exhaustive-deps

  const toggleNotify = async () => {
    if (st.notify) {
      const reg = await navigator.serviceWorker?.getRegistration('/app/')
      const sub = await reg?.pushManager.getSubscription()
      if (sub) { await call('/api/public/app/push/unsubscribe', { endpoint: sub.endpoint }).catch(() => undefined); await sub.unsubscribe() }
      set({ ...st, notify: false }); return
    }
    if (!('Notification' in window) || !('PushManager' in window)) { setMsg(t('install_ios')); return }
    const perm = await Notification.requestPermission()
    if (perm !== 'granted') { setMsg(t('notify_denied')); return }
    try { await syncPush(); set({ ...st, notify: true }); setMsg('') } catch { setMsg(t('notify_later')) }
  }

  // itinérance : code acheté sur un autre site, transféré ici avec le temps et les données restants
  const [roaming, setRoaming] = useState('')
  const moveHere = async (c: { router_id: number; code: string; password: string }) => {
    if (!st.routerId) return
    setRoaming(c.code); setMsg('')
    try {
      const r = await call<{ status: string; message?: string; login_url?: string; router_id?: number }>('/api/public/app/codes/roam',
        { router_id: st.routerId, code: c.code, password: c.password, lang: st.lang })
      if (r.status === 'moved' || r.status === 'local') {
        const rid = r.router_id ?? st.routerId
        set({ ...st, codes: st.codes.map((x) => (x.code === c.code && x.router_id === c.router_id ? { ...x, router_id: rid } : x)) })
        if (r.login_url) location.href = r.login_url
      } else setMsg(r.message || t('st_unknown'))
    } catch (e: any) { setMsg(e.message) } finally { setRoaming('') }
  }

  const remove = (c: { router_id: number; code: string }) => {
    if (!confirm(t('confirm_remove'))) return
    set({ ...st, codes: st.codes.filter((x) => !(x.router_id === c.router_id && x.code === c.code)) })
  }

  return (
    <section className="space-y-4">
      {st.orders.length > 0 && <div className="flex items-center gap-3 rounded-2xl bg-amber-50 p-4 text-sm text-amber-900"><span className="h-4 w-4 animate-spin rounded-full border-2 border-amber-600 border-t-transparent" />{t('pending')}</div>}
      {msg && <div className="rounded-xl bg-rose-50 px-3 py-2 text-sm text-rose-700">{msg}</div>}
      {st.codes.length === 0 && <div className="rounded-2xl bg-white p-6 text-center text-slate-600 shadow-sm">
        <div className="mb-3 text-4xl">📶</div><p className="mb-4 text-sm">{t('no_codes')}</p>
        <button onClick={onBuy} className="w-full rounded-xl py-3 font-semibold text-white" style={{ background: 'var(--p)' }}>{t('tab_buy')}</button>
      </div>}
      {st.codes.map((c) => {
        const s = status[key(c.router_id, c.code)]
        const left = s?.seconds_left != null && s.started ? Math.max(0, s.seconds_left - Math.floor((now - fetchedAt) / 1000)) : s?.seconds_left
        return (
          <div key={key(c.router_id, c.code)} className="rounded-2xl bg-white p-4 shadow-sm">
            <div className="flex items-start justify-between gap-2">
              <div>
                <div className="font-mono text-2xl font-extrabold tracking-widest">{c.code}</div>
                <div className="text-xs text-slate-500">{s?.plan?.name}{s?.plan?.summary ? ` · ${s.plan.summary}` : ''}</div>
              </div>
              {s && <span className={`rounded-full px-2.5 py-1 text-xs font-semibold ${COLORS[s.status] ?? COLORS.unknown}`}>{t(('st_' + s.status) as any)}</span>}
            </div>
            {s && s.status !== 'unknown' && <div className="mt-3 grid grid-cols-2 gap-3 text-sm">
              <div className="rounded-xl bg-slate-50 p-3"><div className="text-xs text-slate-500">{s.started ? t('time_left') : t('valid_for')}</div>
                <div className="text-lg font-bold">{left != null ? fmtDuration(left, t('days')) : '∞'}</div></div>
              <div className="rounded-xl bg-slate-50 p-3"><div className="text-xs text-slate-500">{t('data_left')}</div>
                <div className="text-lg font-bold">{s.bytes_left != null ? fmtBytes(s.bytes_left) : '∞'}</div></div>
              {!s.started && <p className="col-span-2 text-xs text-slate-500">{t('starts_first')}</p>}
            </div>}
            {elsewhere(s) && <p className="mt-3 text-xs text-slate-500">📍 {t('other_site')}</p>}
            <div className="mt-3 flex gap-2">
              {elsewhere(s) && <button onClick={() => moveHere(c)} disabled={roaming === c.code} className="flex-1 rounded-xl py-2.5 font-semibold text-white disabled:opacity-60" style={{ background: 'var(--p)' }}>{roaming === c.code ? '…' : t('use_here')}</button>}
              {!elsewhere(s) && s?.usable && s.login_url && <a href={s.login_url} className="flex-1 rounded-xl py-2.5 text-center font-semibold text-white" style={{ background: 'var(--p)' }}>{t('connect')}</a>}
              {s?.renewable && cfg?.online_payment && <button onClick={() => onRenew(c.code)} className="flex-1 rounded-xl border-2 py-2 font-semibold" style={{ borderColor: 'var(--p)', color: 'var(--p)' }}>{t('renew')}</button>}
              <button onClick={() => remove(c)} className="rounded-xl px-3 py-2 text-sm text-slate-500">{t('remove')}</button>
            </div>
          </div>)
      })}
      {st.codes.length > 0 && cfg?.push_public_key && <label className="flex items-center justify-between gap-3 rounded-2xl bg-white p-4 text-sm shadow-sm">
        <span>🔔 {st.notify ? t('notify_on') : t('notify')} <span className="block text-xs text-slate-500">{cfg.expiry_warning_minutes} min</span></span>
        <input type="checkbox" className="h-5 w-5" checked={st.notify} onChange={toggleNotify} /></label>}
      {adding ? <div className="space-y-3 rounded-2xl bg-white p-4 shadow-sm">
        <input autoFocus inputMode="text" autoCapitalize="off" placeholder={t('code')} value={form.code} onChange={(e) => setForm({ ...form, code: e.target.value })}
          className="w-full rounded-xl border border-slate-200 px-3 py-3 text-center font-mono text-xl tracking-widest" />
        <input placeholder={t('password_opt')} value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm" />
        <div className="flex gap-2"><button onClick={() => setAdding(false)} className="flex-1 rounded-xl py-2.5 text-slate-600">{t('cancel')}</button>
          <button onClick={add} disabled={form.code.trim().length < 3} className="flex-1 rounded-xl py-2.5 font-semibold text-white disabled:opacity-50" style={{ background: 'var(--p)' }}>{t('add')}</button></div>
      </div> : <button onClick={() => setAdding(true)} className="w-full rounded-2xl border-2 border-dashed border-slate-300 py-3 text-sm font-medium text-slate-600">+ {t('add_code')}</button>}
    </section>
  )
}
