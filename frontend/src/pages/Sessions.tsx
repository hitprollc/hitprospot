import { api } from '../lib/api'
import { useI18n } from '../lib/i18nContext'
import { useFetch } from '../lib/useFetch'
import { bytes, dateTime, duration } from '../lib/format'
import { Badge, Button, Card, PageHeader, Table, Td } from '../components/ui'
import { useToast } from '../lib/toast'

export default function Sessions() {
  const { t, lang } = useI18n()
  const toast = useToast()
  const { data, reload, loading } = useFetch<any>('/api/sessions', [], 10000)
  const kick = async (s: any) => {
    try { await api(`/api/sessions/${s.router_id}/kick/${encodeURIComponent(s.id)}`, { method: 'POST' }); toast(`${s.user} ${t('kick').toLowerCase()}`); reload() } catch (e: any) { toast(e.message, 'err') }
  }
  const { data: events } = useFetch<any>('/api/security/events?size=15', [], 30000)
  const items = data?.items || []
  return (
    <>
      <PageHeader title={t('sessions')} subtitle={`${items.length} · ${t('auto_refresh')}`} actions={<Button variant="secondary" loading={loading} onClick={reload}>↻</Button>} />
      {data && Object.keys(data.errors).length > 0 && <div className="mb-4 rounded-xl bg-rose-50 px-4 py-2 text-sm text-rose-700">{Object.entries(data.errors).map(([k, v]) => `#${k}: ${v}`).join(' · ')}</div>}
      <Table head={[t('code'), t('plan'), t('router'), t('ip'), t('mac'), t('uptime'), `↓ ${t('download')}`, `↑ ${t('upload')}`, t('expires'), '']} empty={items.length === 0}>
        {items.map((s: any) => (
          <tr key={`${s.router_id}-${s.id}`}>
            <Td className="font-mono font-semibold">{s.user}</Td><Td>{s.plan_name || '—'}</Td><Td>{s.router_name}</Td>
            <Td className="font-mono text-xs">{s.address}</Td><Td className="font-mono text-xs">{s.mac}</Td>
            <Td>{duration(s.uptime_seconds)}</Td><Td>{bytes(s.bytes_out)}</Td><Td>{bytes(s.bytes_in)}</Td>
            <Td>{dateTime(s.expires_at, lang)}</Td>
            <Td className="text-right"><Button size="sm" variant="dangerGhost" onClick={() => kick(s)}>{t('kick')}</Button></Td>
          </tr>
        ))}
      </Table>
      {events?.items?.length > 0 && (
        <Card title={`${t('refused_attempts')} (${events.total})`} className="mt-6">
          <div className="divide-y divide-slate-100 text-sm dark:divide-slate-800">
            {events.items.map((e: any) => (
              <div key={e.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2">
                <Badge color={e.kind === 'tethering' ? 'amber' : e.kind === 'mac_mismatch' ? 'red' : 'gray'}>{t('ev_' + e.kind)}</Badge>
                {e.code && <span className="font-mono font-semibold">{e.code}</span>}
                <span className="font-mono text-xs text-slate-500">{[e.mac, e.ip].filter(Boolean).join(' · ')}</span>
                <span className="text-xs text-slate-400">{e.router} · {dateTime(e.created_at, lang)}</span>
              </div>
            ))}
          </div>
        </Card>
      )}
    </>
  )
}
