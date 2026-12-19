import { useI18n } from '../lib/i18n'
import { useFetch } from '../lib/useFetch'
import { dateTime } from '../lib/format'
import { Badge, Card, PageHeader, Table, Td } from '../components/ui'

const SC: Record<string, any> = { paid: 'green', pending: 'amber', failed: 'red', cancelled: 'gray' }
export default function Payments() {
  const { t, lang } = useI18n()
  const { data } = useFetch<any>('/api/payments', [], 30000)
  const { data: settings } = useFetch<any>('/api/settings')
  return (
    <>
      <PageHeader title={t('payments')} />
      {settings && <Card title={t('providers')} className="mb-6">
        <div className="grid gap-3 sm:grid-cols-3">
          {Object.entries(settings.system.providers).filter(([n]) => n !== 'demo' || settings.system.demo_mode).map(([n, ok]: any) => (
            <div key={n} className="flex items-center justify-between rounded-xl border border-slate-100 p-3 dark:border-slate-800">
              <span className="font-medium capitalize">{n}</span>
              <div className="flex gap-1"><Badge color={ok ? 'green' : 'gray'}>{ok ? t('configured') : t('not_configured')}</Badge>{settings.payments[`${n}_enabled`] && <Badge color="blue">{t('enabled')}</Badge>}</div>
            </div>
          ))}
        </div>
      </Card>}
      <Table head={[t('date'), t('order'), t('provider'), t('amount'), t('phone'), t('status'), 'Réf.']} empty={data?.items.length === 0}>
        {data?.items.map((p: any) => (
          <tr key={p.id}>
            <Td>{dateTime(p.created_at, lang)}</Td><Td className="font-mono text-xs">{p.order_id}</Td><Td className="capitalize">{p.provider}</Td>
            <Td>{Number(p.amount).toLocaleString()} {p.currency}</Td><Td>{p.payer_phone || '—'}</Td>
            <Td><Badge color={SC[p.status]}>{p.status}</Badge></Td><Td className="font-mono text-xs">{p.provider_reference || '—'}</Td>
          </tr>
        ))}
      </Table>
    </>
  )
}
