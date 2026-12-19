import { api } from '../lib/api'
import { useI18n } from '../lib/i18n'
import { useFetch } from '../lib/useFetch'
import { bytes, dateTime, duration } from '../lib/format'
import { Button, PageHeader, Table, Td, useToast } from '../components/ui'

export default function Sessions() {
  const { t, lang } = useI18n()
  const toast = useToast()
  const { data, reload, loading } = useFetch<any>('/api/sessions', [], 10000)
  const kick = async (s: any) => {
    try { await api(`/api/sessions/${s.router_id}/kick/${encodeURIComponent(s.id)}`, { method: 'POST' }); toast(`${s.user} ${t('kick').toLowerCase()}`); reload() } catch (e: any) { toast(e.message, 'err') }
  }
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
    </>
  )
}
