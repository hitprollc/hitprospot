import { useState } from 'react'
import { api } from '../lib/api'
import { useI18n } from '../lib/i18nContext'
import { useFetch } from '../lib/useFetch'
import { useToast } from '../lib/toast'
import { useAuth } from '../lib/authContext'
import { Badge, Button, Card, Field, Input, PageHeader, Select, Stat, Table, Td } from '../components/ui'

const mbps = (bps: number) => `${(bps / 1e6).toFixed(bps >= 1e7 ? 0 : 1)} Mb/s`

export default function Bandwidth() {
  const { t } = useI18n()
  const toast = useToast()
  const { user } = useAuth()
  const isAdmin = user?.role === 'admin'
  const { data: routers } = useFetch<any[]>('/api/routers')
  const [rid, setRid] = useState<number | null>(null)
  const routerId = rid ?? routers?.[0]?.id
  const { data: cfg, reload: reloadCfg } = useFetch<any>(routerId ? `/api/bandwidth/routers/${routerId}` : null)
  const { data: live, error, reload } = useFetch<any>(routerId ? `/api/bandwidth/routers/${routerId}/live` : null, [], 5000)
  const [edit, setEdit] = useState<{ down_mbps: number; up_mbps: number; headroom_pct: number } | null>(null)
  const [busy, setBusy] = useState(false)
  const base = cfg?.config ?? cfg?.suggested
  const form = edit ?? { down_mbps: base?.down_mbps ?? 0, up_mbps: base?.up_mbps ?? 0, headroom_pct: cfg?.config?.headroom_pct ?? 90 }
  const setForm = setEdit

  const apply = async (enabled: boolean) => {
    setBusy(true)
    try {
      await api(`/api/bandwidth/routers/${routerId}/parent`, { body: { ...form, enabled } })
      toast(enabled ? t('bw_applied') : t('bw_removed')); setEdit(null); reloadCfg(); reload()
    } catch (e: any) { toast(e.message, 'err') }
    setBusy(false)
  }

  const util = live?.utilization_pct
  return (
    <>
      <PageHeader title={t('bandwidth')} subtitle={t('bw_sub')} actions={routers && routers.length > 1 &&
        <Select className="w-auto" value={routerId} onChange={(e) => { setRid(Number(e.target.value)); setEdit(null) }}>
          {routers.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}</Select>} />

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label={`↓ ${t('wan_download')}`} value={live ? mbps(live.total.down) : '—'} sub={live?.capacity?.down_mbps ? `/ ${live.capacity.down_mbps} Mb/s` : undefined} />
        <Stat label={`↑ ${t('wan_upload')}`} value={live ? mbps(live.total.up) : '—'} sub={live?.capacity?.up_mbps ? `/ ${live.capacity.up_mbps} Mb/s` : undefined} />
        <Stat label={t('bw_utilization')} value={util != null ? `${util} %` : '—'} sub={util != null && util >= 85 ? t('bw_saturated') : undefined} />
        <Stat label={t('bw_clients')} value={live ? String(live.clients.length) : '—'} sub={live ? `${live.active_codes} ${t('bw_active_codes')}` : undefined} />
      </div>
      {error && <p className="mt-3 text-sm text-rose-600">{error}</p>}

      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <Card title={t('bw_fair')} className="lg:col-span-1">
          <p className="mb-4 text-sm text-slate-500">{t('bw_fair_hint')}</p>
          <div className="mb-4">{cfg?.config
            ? <Badge color="green">{t('bw_active')} · {cfg.config.max_limit} · {cfg.config.target}</Badge>
            : <Badge color="gray">{t('bw_inactive')}</Badge>}</div>
          <div className="grid grid-cols-2 gap-3">
            <Field label={`${t('wan_capacity')} ↓ (Mb/s)`}><Input type="number" min={0} disabled={!isAdmin} value={form.down_mbps} onChange={(e) => setForm({ ...form, down_mbps: Number(e.target.value) })} /></Field>
            <Field label={`${t('wan_capacity')} ↑ (Mb/s)`}><Input type="number" min={0} disabled={!isAdmin} value={form.up_mbps} onChange={(e) => setForm({ ...form, up_mbps: Number(e.target.value) })} /></Field>
            <Field label={t('bw_headroom')} hint={t('bw_headroom_hint')} className="col-span-2"><Input type="number" min={50} max={100} disabled={!isAdmin} value={form.headroom_pct} onChange={(e) => setForm({ ...form, headroom_pct: Number(e.target.value) })} /></Field>
          </div>
          {cfg && !cfg.config && cfg.suggested.down_mbps > 0 && <p className="mt-2 text-xs text-slate-400">{t('bw_from_wan')}</p>}
          {isAdmin && <div className="mt-4 flex flex-wrap justify-end gap-2">
            {cfg?.config && <Button variant="secondary" loading={busy} onClick={() => apply(false)}>{t('bw_disable')}</Button>}
            <Button loading={busy} onClick={() => apply(true)}>{cfg?.config ? t('bw_update') : t('bw_enable')}</Button>
          </div>}
        </Card>

        <Card title={t('bw_live')} className="lg:col-span-2">
          {live && live.clients.length === 0 && <p className="text-sm text-slate-500">{t('bw_no_clients')}</p>}
          {live && live.clients.length > 0 && <Table head={[t('code'), t('plan'), '↓', '↑', t('bw_share'), '']}>
            {live.clients.map((c: any) => <tr key={`${c.code}-${c.address}`}>
              <Td><div className="font-mono font-medium">{c.code}</div><div className="text-xs text-slate-400">{c.address}</div></Td>
              <Td>{c.plan || '—'}<div className="text-xs text-slate-400">{c.max_limit}</div></Td>
              <Td className="font-medium">{mbps(c.rate_down)}</Td>
              <Td>{mbps(c.rate_up)}</Td>
              <Td><div className="flex items-center gap-2"><div className="h-1.5 w-20 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
                <div className={c.heavy ? 'h-full bg-amber-500' : 'h-full bg-brand-600'} style={{ width: `${c.share_pct}%` }} /></div><span className="text-xs">{c.share_pct} %</span></div></Td>
              <Td>{c.fup && <Badge color="gray">FUP</Badge>} {c.heavy && <Badge color="amber">{t('bw_heavy')}</Badge>}</Td>
            </tr>)}
          </Table>}
          <p className="mt-3 text-xs text-slate-400">{t('bw_live_hint')}</p>
        </Card>
      </div>
    </>
  )
}
