import { useState } from 'react'
import { api } from '../lib/api'
import { useI18n } from '../lib/i18nContext'
import { useFetch } from '../lib/useFetch'
import { bytes, money, planDuration, rate } from '../lib/format'
import { Badge, Button, Field, Input, Modal, PageHeader, Select, Textarea, Toggle } from '../components/ui'
import { useToast } from '../lib/toast'
import { Icon } from '../components/icons'
import { useAuth } from '../lib/authContext'

const UNITS = [{ k: 'minutes', s: 60 }, { k: 'hours', s: 3600 }, { k: 'days', s: 86400 }]
const split = (sec: number) => { for (const u of [...UNITS].reverse()) if (sec && sec % u.s === 0) return { v: sec / u.s, u: u.s }; return { v: sec / 60, u: 60 } }

function DurationInput({ value, onChange, allowZero }: { value: number; onChange: (s: number) => void; allowZero?: boolean }) {
  const { t } = useI18n()
  const { v, u } = split(value)
  return (
    <div className="flex gap-2">
      <Input type="number" min={allowZero ? 0 : 1} value={value ? v : 0} onChange={(e) => onChange(Math.max(0, Number(e.target.value)) * u)} />
      <Select className="w-32" value={u} onChange={(e) => onChange((value ? v : 0) * Number(e.target.value))}>{UNITS.map((x) => <option key={x.s} value={x.s}>{t(x.k)}</option>)}</Select>
    </div>
  )
}

const EMPTY = { code: '', name: '', description: '', validity_seconds: 86400, uptime_limit_seconds: 0, data_limit_bytes: 0, rate_down: '2M', rate_up: '1M', shared_users: 1, lock_mac: false, priority: 8, burst_down: '', burst_up: '', burst_time: 0, min_down: '', min_up: '', fup_bytes: 0, fup_rate_down: '', fup_rate_up: '', price_htg: 0, price_usd: 0, is_active: true, is_public: true, color: '#7459f5', sort_order: 0 }

export default function Plans() {
  const { t, lang, currency } = useI18n()
  const toast = useToast()
  const { user } = useAuth()
  const { data, reload } = useFetch<any[]>('/api/plans')
  const { data: settings } = useFetch<any>('/api/settings')
  const [form, setForm] = useState<any | null>(null)
  const rateHtg = settings?.currency?.usd_to_htg || 132

  const save = async () => {
    try {
      const r = await api<any>(form.id ? `/api/plans/${form.id}` : '/api/plans', { method: form.id ? 'PUT' : 'POST', body: form })
      const errs = Object.entries(r.sync || {}).filter(([, v]) => v)
      toast(errs.length ? `${t('saved')} · ${errs.map(([k, v]) => `${k}: ${v}`).join(' · ')}` : t('saved'), errs.length ? 'err' : 'ok')
      setForm(null); reload()
    } catch (e: any) { toast(e.message, 'err') }
  }
  return (
    <>
      <PageHeader title={t('plans')} actions={user?.role === 'admin' && <Button onClick={() => setForm({ ...EMPTY })}><Icon name="plus" className="h-4 w-4" />{t('add')}</Button>} />
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {data?.map((p) => (
          <div key={p.id} className="relative overflow-hidden rounded-2xl border border-slate-200/80 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <div className="absolute inset-x-0 top-0 h-1" style={{ background: p.color }} />
            <div className="flex items-start justify-between">
              <div><div className="font-semibold">{p.name}</div><div className="text-xs text-slate-400">{p.profile_name}</div></div>
              <div className="flex gap-1">{!p.is_active && <Badge>off</Badge>}{!p.is_public && <Badge color="amber">privé</Badge>}</div>
            </div>
            <div className="mt-3 text-2xl font-bold">{money(currency === 'USD' ? p.price_usd : p.price_htg, currency, lang)}</div>
            <div className="text-xs text-slate-400">{money(currency === 'USD' ? p.price_htg : p.price_usd, currency === 'USD' ? 'HTG' : 'USD', lang)}</div>
            <dl className="mt-4 grid grid-cols-2 gap-2 text-sm">
              <div><dt className="text-xs text-slate-500">{t('validity')}</dt><dd className="font-medium">{planDuration(p.validity_seconds, t)}</dd></div>
              <div><dt className="text-xs text-slate-500">{t('speed')}</dt><dd className="font-medium">↓{rate(p.rate_down)} ↑{rate(p.rate_up)}{p.burst_down && <span className="text-xs text-slate-400"> ⚡{rate(p.burst_down)}</span>}{p.fup_bytes > 0 && <span className="text-xs text-slate-400"> · FUP</span>}</dd></div>
              <div><dt className="text-xs text-slate-500">{t('data_limit')}</dt><dd className="font-medium">{p.data_limit_bytes ? bytes(p.data_limit_bytes) : t('unlimited')}</dd></div>
              <div><dt className="text-xs text-slate-500">{t('devices')}</dt><dd className="font-medium">{p.shared_users}{p.lock_mac && ' 🔒'}</dd></div>
            </dl>
            {user?.role === 'admin' && <div className="mt-4 flex gap-2">
              <Button size="sm" variant="secondary" onClick={() => setForm({ ...p })}>{t('edit')}</Button>
              <Button size="sm" variant="dangerGhost" onClick={async () => { if (confirm(t('confirm_delete'))) { await api(`/api/plans/${p.id}`, { method: 'DELETE' }); reload() } }}>{t('delete')}</Button>
            </div>}
          </div>
        ))}
      </div>
      <Modal open={!!form} onClose={() => setForm(null)} title={form?.id ? t('edit') : t('add')} wide>
        {form && (
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t('name')}><Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="1 jour" /></Field>
            <Field label={t('code')} hint="a-z, 0-9, - (profil MikroTik hps-…)"><Input disabled={!!form.id} value={form.code} onChange={(e) => setForm({ ...form, code: e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, '') })} placeholder="1j" /></Field>
            <Field label={t('validity')} hint={t('validity_hint')}><DurationInput value={form.validity_seconds} onChange={(s) => setForm({ ...form, validity_seconds: s })} allowZero /></Field>
            <Field label={t('uptime_limit')} hint={`0 = ${t('unlimited')}`}><DurationInput value={form.uptime_limit_seconds} onChange={(s) => setForm({ ...form, uptime_limit_seconds: s })} allowZero /></Field>
            <Field label={`${t('data_limit')} (Go)`} hint={`0 = ${t('unlimited')}`}><Input type="number" min={0} step="0.5" value={form.data_limit_bytes / 1024 ** 3} onChange={(e) => setForm({ ...form, data_limit_bytes: Math.round(Number(e.target.value) * 1024 ** 3) })} /></Field>
            <Field label={t('devices')}><Input type="number" min={1} max={50} value={form.shared_users} onChange={(e) => setForm({ ...form, shared_users: Number(e.target.value), lock_mac: Number(e.target.value) === 1 && form.lock_mac })} /></Field>
            <Field label={t('lock_mac')} hint={form.shared_users === 1 ? t('lock_mac_hint') : t('lock_mac_needs_one')}><Toggle checked={!!form.lock_mac} onChange={(v) => form.shared_users === 1 && setForm({ ...form, lock_mac: v })} label={form.lock_mac ? '🔒' : '—'} /></Field>
            <Field label={`${t('speed')} ${t('download')}`} hint="512k, 2M, 10M"><Input value={form.rate_down} onChange={(e) => setForm({ ...form, rate_down: e.target.value })} /></Field>
            <Field label={`${t('speed')} ${t('upload')}`} hint="512k, 1M, 5M"><Input value={form.rate_up} onChange={(e) => setForm({ ...form, rate_up: e.target.value })} /></Field>
            <details className="rounded-xl border border-slate-200 p-3 sm:col-span-2 dark:border-slate-800" open={!!(form.burst_down || form.burst_up || form.min_down || form.fup_bytes || form.priority !== 8)}>
              <summary className="cursor-pointer text-sm font-medium">{t('bw_advanced')}</summary>
              <div className="mt-3 grid gap-4 sm:grid-cols-2">
                <Field label={t('bw_priority')} hint={t('bw_priority_hint')}><Select value={form.priority} onChange={(e) => setForm({ ...form, priority: Number(e.target.value) })}>
                  {[1, 2, 3, 4, 5, 6, 7, 8].map((n) => <option key={n} value={n}>{n}{n === 1 ? ` · ${t('bw_highest')}` : n === 8 ? ` · ${t('bw_normal')}` : ''}</option>)}</Select></Field>
                <Field label={t('bw_burst_time')} hint={t('bw_burst_hint')}><Input type="number" min={0} max={600} value={form.burst_time} onChange={(e) => setForm({ ...form, burst_time: Number(e.target.value) })} /></Field>
                <Field label={`${t('bw_burst')} ↓`} hint={`${t('bw_empty_none')} · > ${form.rate_down}`}><Input value={form.burst_down} placeholder="8M" onChange={(e) => setForm({ ...form, burst_down: e.target.value.trim() })} /></Field>
                <Field label={`${t('bw_burst')} ↑`} hint={`${t('bw_empty_none')} · > ${form.rate_up}`}><Input value={form.burst_up} placeholder="2M" onChange={(e) => setForm({ ...form, burst_up: e.target.value.trim() })} /></Field>
                <Field label={`${t('bw_min')} ↓`} hint={t('bw_min_hint')}><Input value={form.min_down} placeholder="512k" onChange={(e) => setForm({ ...form, min_down: e.target.value.trim() })} /></Field>
                <Field label={`${t('bw_min')} ↑`}><Input value={form.min_up} placeholder="128k" onChange={(e) => setForm({ ...form, min_up: e.target.value.trim() })} /></Field>
                <Field label={`${t('bw_fup')} (Go)`} hint={t('bw_fup_hint')}><Input type="number" min={0} step="0.5" value={form.fup_bytes / 1024 ** 3} onChange={(e) => setForm({ ...form, fup_bytes: Math.round(Number(e.target.value) * 1024 ** 3) })} /></Field>
                <div className="grid grid-cols-2 gap-2">
                  <Field label={`${t('bw_fup_rate')} ↓`}><Input value={form.fup_rate_down} placeholder="1M" disabled={!form.fup_bytes} onChange={(e) => setForm({ ...form, fup_rate_down: e.target.value.trim() })} /></Field>
                  <Field label="↑"><Input value={form.fup_rate_up} placeholder="256k" disabled={!form.fup_bytes} onChange={(e) => setForm({ ...form, fup_rate_up: e.target.value.trim() })} /></Field>
                </div>
              </div>
            </details>
            <Field label={`${t('price')} HTG`}><Input type="number" min={0} value={form.price_htg} onChange={(e) => setForm({ ...form, price_htg: e.target.value })} /></Field>
            <Field label={`${t('price')} USD`} hint={`≈ ${(Number(form.price_htg) / rateHtg).toFixed(2)} USD`}><Input type="number" min={0} step="0.01" value={form.price_usd} onChange={(e) => setForm({ ...form, price_usd: e.target.value })} /></Field>
            <Field label={t('description')} className="sm:col-span-2"><Textarea rows={2} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} /></Field>
            <Field label={t('color')}><Input type="color" className="h-10 p-1" value={form.color} onChange={(e) => setForm({ ...form, color: e.target.value })} /></Field>
            <div className="flex flex-col justify-end gap-2">
              <Toggle checked={form.is_active} onChange={(v) => setForm({ ...form, is_active: v })} label={t('active')} />
              <Toggle checked={form.is_public} onChange={(v) => setForm({ ...form, is_public: v })} label={t('public_plan')} />
            </div>
            <div className="flex justify-end gap-2 sm:col-span-2"><Button variant="secondary" onClick={() => setForm(null)}>{t('cancel')}</Button><Button onClick={save}>{t('save')}</Button></div>
          </div>
        )}
      </Modal>
    </>
  )
}
