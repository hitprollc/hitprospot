import { useState } from 'react'
import { api } from '../lib/api'
import { useI18n } from '../lib/i18nContext'
import { useFetch } from '../lib/useFetch'
import { bytes, dateTime, duration } from '../lib/format'
import { useToast } from '../lib/toast'
import { useAuth } from '../lib/authContext'
import { Badge, Button, Card, Dot, Field, Input, Modal, PageHeader, Select, Table, Td, Textarea, Toggle } from '../components/ui'
import { Icon } from '../components/icons'
import { MiniChart } from '../components/MiniChart'

const DOWN = '#4f46e5' // descendant
const UP = '#d97706' // montant
const mbps = (bps: number) => `${(bps / 1e6).toFixed(bps >= 1e7 ? 0 : 1)} Mb/s`
const EMPTY = { name: 'Starlink', interface: 'ether1', gateway: '', kind: 'starlink', role: 'primary', priority: 1, weight: 1, capacity_down_mbps: 0, capacity_up_mbps: 0, ping_target: '1.1.1.1', enabled: true }

function Meter({ value, max }: { value: number; max: number }) {
  if (!max) return null
  const pct = Math.min(100, (value / (max * 1e6)) * 100)
  return <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
    <div className={pct >= 90 ? 'h-full bg-rose-500' : pct >= 70 ? 'h-full bg-amber-500' : 'h-full bg-brand-600'} style={{ width: `${pct}%` }} /></div>
}

function LinkCharts({ link }: { link: any }) {
  const { t } = useI18n()
  const [hours, setHours] = useState(24)
  const { data } = useFetch<any[]>(`/api/wan/links/${link.id}/series?hours=${hours}`, [], 60000)
  const times = data?.map((p) => p.t) ?? []
  return (
    <Card title={`${link.name} · ${t('wan_history')}`} action={<Select className="w-auto" value={hours} onChange={(e) => setHours(Number(e.target.value))}>
      <option value={6}>6 h</option><option value={24}>24 h</option><option value={168}>7 {t('days_short')}</option><option value={720}>30 {t('days_short')}</option></Select>}>
      <div className="grid gap-6 lg:grid-cols-2">
        <div><div className="mb-1 text-sm font-medium">{t('wan_throughput')}</div>
          <MiniChart times={times} format={mbps} gaps={data?.map((p) => p.down)} series={[
            { key: 'rx', label: t('wan_download'), color: DOWN, values: data?.map((p) => p.rx_bps) ?? [] },
            { key: 'tx', label: t('wan_upload'), color: UP, values: data?.map((p) => p.tx_bps) ?? [] }]} /></div>
        <div><div className="mb-1 text-sm font-medium">{t('wan_latency')}</div>
          <MiniChart times={times} format={(v) => `${Math.round(v)} ms`} gaps={data?.map((p) => p.down)} series={[
            { key: 'lat', label: t('wan_latency'), color: DOWN, values: data?.map((p) => p.latency_ms) ?? [] }]} /></div>
      </div>
    </Card>
  )
}

export default function Wan() {
  const { t, lang } = useI18n()
  const toast = useToast()
  const { user } = useAuth()
  const isAdmin = user?.role === 'admin'
  const { data: routers } = useFetch<any[]>('/api/routers')
  const [rid, setRid] = useState<number | null>(null)
  const routerId = rid ?? routers?.[0]?.id
  const { data, reload } = useFetch<any>(routerId ? `/api/wan?router_id=${routerId}` : null, [], 30000)
  const [form, setForm] = useState<any | null>(null)
  const [found, setFound] = useState<any[] | null>(null)
  const [script, setScript] = useState<{ mode: string; lan_interface: string; text: string } | null>(null)
  const [sel, setSel] = useState<number | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const links: any[] = data?.links ?? []
  const selected = links.find((l) => l.id === sel) ?? links[0]

  const save = async () => {
    try {
      const body = { ...form, router_id: routerId }
      await api(form.id ? `/api/wan/links/${form.id}` : '/api/wan/links', { method: form.id ? 'PUT' : 'POST', body })
      setForm(null); reload(); toast(t('saved'))
    } catch (e: any) { toast(e.message, 'err') }
  }
  const remove = async (id: number) => {
    if (!confirm(t('confirm_delete'))) return
    try { await api(`/api/wan/links/${id}`, { method: 'DELETE' }); reload() } catch (e: any) { toast(e.message, 'err') }
  }
  const detect = async () => {
    setBusy('detect')
    try { setFound(await api(`/api/wan/routers/${routerId}/detect`, { method: 'POST' })) } catch (e: any) { toast(e.message, 'err') }
    setBusy(null)
  }
  const speed = async (linkId?: number) => {
    setBusy(`speed${linkId ?? ''}`)
    try {
      const r = await api<any>(`/api/wan/routers/${routerId}/speedtest${linkId ? `?link_id=${linkId}` : ''}`, { method: 'POST' })
      toast(r.status === 'ok' ? `${t('wan_speedtest')} : ${r.down_mbps} Mb/s` : r.error, r.status === 'ok' ? undefined : 'err'); reload()
    } catch (e: any) { toast(e.message, 'err') }
    setBusy(null)
  }
  const genScript = async (mode: string, lan: string) => {
    try {
      const r = await api<any>(`/api/wan/routers/${routerId}/script`, { body: { mode, lan_interface: lan } })
      setScript({ mode, lan_interface: lan, text: r.script })
    } catch (e: any) { setScript({ mode, lan_interface: lan, text: '' }); toast(e.message, 'err') }
  }

  return (
    <>
      <PageHeader title={t('wan')} subtitle={t('wan_sub')} actions={<div className="flex flex-wrap gap-2">
        {routers && routers.length > 1 && <Select className="w-auto" value={routerId} onChange={(e) => { setRid(Number(e.target.value)); setSel(null) }}>
          {routers.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}</Select>}
        {isAdmin && <Button variant="secondary" loading={busy === 'detect'} onClick={detect}>{t('wan_detect')}</Button>}
        {isAdmin && links.length >= 2 && <Button variant="secondary" onClick={() => genScript('failover', 'bridge-hotspot')}>{t('wan_multiwan')}</Button>}
        {isAdmin && <Button onClick={() => setForm({ ...EMPTY })}><Icon name="plus" className="h-4 w-4" />{t('add')}</Button>}
      </div>} />

      {data && links.length === 0 && <Card><p className="text-sm text-slate-500">{t('wan_empty')}</p></Card>}

      <div className="grid gap-4 lg:grid-cols-2">
        {links.map((l) => (
          <Card key={l.id} className={selected?.id === l.id ? 'ring-2 ring-brand-500/40' : ''}>
            <div className="flex items-start justify-between gap-3">
              <button className="text-left" onClick={() => setSel(l.id)}>
                <div className="flex items-center gap-2 font-semibold"><Dot on={!!l.online} />{l.name}
                  <Badge color={l.online === false ? 'red' : l.online ? 'green' : 'gray'}>{l.online === false ? t('wan_down') : l.online ? t('online') : '—'}</Badge></div>
                <div className="mt-0.5 text-xs text-slate-400">{l.interface} · {l.gateway || '—'} · {t('wan_role_' + l.role)} #{l.priority}{!l.enabled && ` · ${t('st_disabled')}`}</div>
              </button>
              <div className="flex shrink-0 gap-1">
                <Button size="sm" variant="secondary" loading={busy === `speed${l.id}`} onClick={() => speed(l.id)}>{t('wan_speedtest')}</Button>
                {isAdmin && <Button size="sm" variant="ghost" onClick={() => setForm({ ...l })}>{t('edit')}</Button>}
              </div>
            </div>
            <div className="mt-4 grid grid-cols-2 gap-4 text-sm sm:grid-cols-4">
              <div><div className="text-xs text-slate-500">↓ {t('wan_download')}</div><div className="font-semibold">{mbps(l.rx_bps)}</div><Meter value={l.rx_bps} max={l.capacity_down_mbps} /></div>
              <div><div className="text-xs text-slate-500">↑ {t('wan_upload')}</div><div className="font-semibold">{mbps(l.tx_bps)}</div><Meter value={l.tx_bps} max={l.capacity_up_mbps} /></div>
              <div><div className="text-xs text-slate-500">{t('wan_latency')}</div><div className="font-semibold">{l.latency_ms != null ? `${Math.round(l.latency_ms)} ms` : '—'}</div></div>
              <div><div className="text-xs text-slate-500">{t('wan_loss')}</div><div className={Number(l.loss_pct) >= 5 ? 'font-semibold text-rose-600' : 'font-semibold'}>{l.loss_pct != null ? `${l.loss_pct} %` : '—'}</div></div>
            </div>
            <div className="mt-4 grid grid-cols-2 gap-4 border-t border-slate-100 pt-3 text-xs text-slate-500 sm:grid-cols-4 dark:border-slate-800">
              <div>{t('wan_availability')} 24 h<div className="text-sm font-medium text-slate-900 dark:text-slate-100">{l.availability['24h'] != null ? `${l.availability['24h']} %` : '—'}</div>
                <div>7 j {l.availability['7d'] ?? '—'} % · 30 j {l.availability['30d'] ?? '—'} %</div></div>
              <div>{t('wan_usage_today')}<div className="text-sm font-medium text-slate-900 dark:text-slate-100">{bytes(l.usage.today.rx_bytes + l.usage.today.tx_bytes)}</div></div>
              <div>{t('this_month')}<div className="text-sm font-medium text-slate-900 dark:text-slate-100">{bytes(l.usage.month.rx_bytes + l.usage.month.tx_bytes)}</div></div>
              <div>{t('wan_last_test')}<div className="text-sm font-medium text-slate-900 dark:text-slate-100">{l.last_speedtest ? (l.last_speedtest.down_mbps != null ? `${l.last_speedtest.down_mbps} Mb/s` : t('ren_failed')) : '—'}</div>{l.last_speedtest && <div>{dateTime(l.last_speedtest.ts, lang)}</div>}</div>
            </div>
          </Card>
        ))}
      </div>

      {selected && <div className="mt-6"><LinkCharts key={selected.id} link={selected} /></div>}

      {data && data.outages.length > 0 && <div className="mt-6"><Card title={t('wan_outages')}>
        <Table head={[t('wan_link'), t('wan_start'), t('wan_end'), t('wan_duration'), t('wan_reason')]}>
          {data.outages.map((o: any) => <tr key={o.id}>
            <Td>{links.find((l) => l.id === o.link_id)?.name}</Td><Td>{dateTime(o.started_at, lang)}</Td>
            <Td>{o.ended_at ? dateTime(o.ended_at, lang) : <Badge color="red">{t('wan_ongoing')}</Badge>}</Td>
            <Td>{duration(o.duration_s)}</Td><Td className="text-slate-500">{o.reason}</Td></tr>)}
        </Table></Card></div>}

      <Modal open={!!form} onClose={() => setForm(null)} title={form?.id ? t('edit') : t('add')}>
        {form && <div className="grid gap-4 sm:grid-cols-2">
          <Field label={t('name')}><Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
          <Field label={t('wan_kind')}><Select value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}>
            {['starlink', 'fibre', '4g', 'autre'].map((k) => <option key={k} value={k}>{k}</option>)}</Select></Field>
          <Field label={t('wan_interface')}><Input value={form.interface} onChange={(e) => setForm({ ...form, interface: e.target.value })} /></Field>
          <Field label={t('wan_gateway')}><Input value={form.gateway} placeholder="100.64.0.1" onChange={(e) => setForm({ ...form, gateway: e.target.value })} /></Field>
          <Field label={t('wan_role')}><Select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
            {['primary', 'backup', 'balance'].map((k) => <option key={k} value={k}>{t('wan_role_' + k)}</option>)}</Select></Field>
          <Field label={t('wan_priority')}><Input type="number" min={1} max={20} value={form.priority} onChange={(e) => setForm({ ...form, priority: Number(e.target.value) })} /></Field>
          <Field label={`${t('wan_capacity')} ↓ (Mb/s)`}><Input type="number" min={0} value={form.capacity_down_mbps} onChange={(e) => setForm({ ...form, capacity_down_mbps: Number(e.target.value) })} /></Field>
          <Field label={`${t('wan_capacity')} ↑ (Mb/s)`}><Input type="number" min={0} value={form.capacity_up_mbps} onChange={(e) => setForm({ ...form, capacity_up_mbps: Number(e.target.value) })} /></Field>
          <Field label={t('wan_ping_target')}><Input value={form.ping_target} onChange={(e) => setForm({ ...form, ping_target: e.target.value })} /></Field>
          <Field label={t('wan_weight')}><Input type="number" min={1} max={10} value={form.weight} onChange={(e) => setForm({ ...form, weight: Number(e.target.value) })} /></Field>
          <div className="sm:col-span-2"><Toggle checked={form.enabled} onChange={(v) => setForm({ ...form, enabled: v })} label={t('active')} /></div>
          <div className="flex justify-between gap-2 sm:col-span-2">
            <div>{form.id && <Button variant="dangerGhost" onClick={() => { remove(form.id); setForm(null) }}>{t('delete')}</Button>}</div>
            <div className="flex gap-2"><Button variant="secondary" onClick={() => setForm(null)}>{t('cancel')}</Button><Button onClick={save}>{t('save')}</Button></div>
          </div>
        </div>}
      </Modal>

      <Modal open={!!found} onClose={() => setFound(null)} title={t('wan_detect')}>
        {found && <div className="space-y-2">
          {found.length === 0 && <p className="text-sm text-slate-500">—</p>}
          {found.map((f) => <div key={f.interface} className="flex items-center justify-between rounded-xl border border-slate-100 p-3 text-sm dark:border-slate-800">
            <div><div className="font-medium">{f.interface}</div><div className="text-xs text-slate-400">{f.gateway} · {f.source}</div></div>
            {f.known ? <Badge>{t('wan_known')}</Badge> : <Button size="sm" onClick={() => { setForm({ ...EMPTY, name: `Starlink ${links.length + 1}`, interface: f.interface, gateway: f.gateway.split('%')[0], priority: links.length + 1, role: links.length ? 'backup' : 'primary', ping_target: ['1.1.1.1', '8.8.8.8', '9.9.9.9'][links.length % 3] }); setFound(null) }}>{t('add')}</Button>}
          </div>)}
        </div>}
      </Modal>

      <Modal wide open={!!script} onClose={() => setScript(null)} title={t('wan_multiwan')}>
        {script && <div className="space-y-4">
          <p className="text-sm text-slate-500">{t('wan_script_hint')}</p>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t('mode')}><Select value={script.mode} onChange={(e) => genScript(e.target.value, script.lan_interface)}>
              <option value="failover">{t('wan_failover')}</option><option value="balance">{t('wan_balance')}</option></Select></Field>
            <Field label={t('wan_lan_interface')}><Input value={script.lan_interface} onChange={(e) => setScript({ ...script, lan_interface: e.target.value })} onBlur={() => genScript(script.mode, script.lan_interface)} /></Field>
          </div>
          <Textarea readOnly rows={16} className="font-mono text-xs" value={script.text} />
          <div className="flex justify-end"><Button disabled={!script.text} onClick={() => { navigator.clipboard.writeText(script.text); toast(t('copied')) }}>{t('copy')}</Button></div>
        </div>}
      </Modal>
    </>
  )
}
