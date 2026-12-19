import { useState } from 'react'
import { api } from '../lib/api'
import { useI18n } from '../lib/i18n'
import { useFetch } from '../lib/useFetch'
import { dateTime } from '../lib/format'
import { Badge, Button, Card, PageHeader, Select, Table, Td, useToast } from '../components/ui'
import { PROVIDER_LABEL } from './Portal'

const SC: Record<string, any> = { paid: 'green', pending: 'amber', failed: 'red', cancelled: 'gray' }
const MANUAL = ['zelle']

export default function Payments() {
  const { t, lang } = useI18n()
  const toast = useToast()
  const [status, setStatus] = useState('')
  const [busy, setBusy] = useState<string | null>(null)
  const { data, reload } = useFetch<any>(`/api/payments${status ? `?status=${status}` : ''}`, [], 20000)
  const { data: pending } = useFetch<any>('/api/payments?status=pending&size=200', [data])
  const { data: settings } = useFetch<any>('/api/settings')
  const toValidate = pending?.items.filter((p: any) => MANUAL.includes(p.provider)).length || 0
  const act = async (p: any, action: string) => {
    if (action === 'approve' && !confirm(`${t('confirm_approve')}\n${p.order_id} · ${Number(p.amount).toFixed(2)} ${p.currency}`)) return
    setBusy(`${p.id}-${action}`)
    try {
      const r = await api<any>(`/api/payments/${p.id}/${action}`, { method: 'POST', body: {} })
      toast(`${p.order_id} : ${t('ps_' + r.status)}`, r.status === 'failed' ? 'err' : 'ok'); reload()
    } catch (e: any) { toast(e.message, 'err') }
    setBusy(null)
  }
  return (
    <>
      <PageHeader title={t('payments')} subtitle={toValidate ? <Badge color="amber">{toValidate} {t('to_validate')}</Badge> : undefined}
        actions={<Select className="w-auto" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">{t('status')} : {t('all')}</option>{['pending', 'paid', 'failed', 'cancelled'].map((s) => <option key={s} value={s}>{t('ps_' + s)}</option>)}</Select>} />
      {settings && <Card title={t('providers')} className="mb-6">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {Object.entries(settings.system.providers).filter(([n]) => n !== 'demo' || settings.system.demo_mode).map(([n, ok]: any) => (
            <div key={n} className="flex items-center justify-between gap-2 rounded-xl border border-slate-100 p-3 dark:border-slate-800">
              <span className="font-medium">{PROVIDER_LABEL[n] || n}</span>
              <div className="flex flex-wrap justify-end gap-1"><Badge color={ok ? 'green' : 'gray'}>{ok ? t('configured') : t('src_none')}</Badge>{settings.payments[`${n}_enabled`] && <Badge color="blue">{t('enabled')}</Badge>}</div>
            </div>
          ))}
        </div>
      </Card>}
      <Table head={[t('date'), t('order'), t('provider'), t('amount'), t('payer'), t('status'), 'Réf.', '']} empty={data?.items.length === 0}>
        {data?.items.map((p: any) => (
          <tr key={p.id} className={p.status === 'pending' && MANUAL.includes(p.provider) ? 'bg-amber-50/50 dark:bg-amber-500/5' : ''}>
            <Td>{dateTime(p.created_at, lang)}</Td><Td className="font-mono text-xs">{p.order_id}</Td><Td>{PROVIDER_LABEL[p.provider] || p.provider}</Td>
            <Td className="font-medium">{Number(p.amount).toLocaleString(undefined, { minimumFractionDigits: p.currency === 'USD' ? 2 : 0 })} {p.currency}</Td>
            <Td><div>{p.payer_name || p.payer_phone || '—'}</div>{p.payer_name && p.payer_phone && <div className="text-xs text-slate-400">{p.payer_phone}</div>}</Td>
            <Td><Badge color={SC[p.status]}>{t('ps_' + p.status)}</Badge></Td>
            <Td className="font-mono text-xs">{p.confirmation || p.provider_reference || '—'}</Td>
            <Td className="text-right">{p.status === 'pending' && (MANUAL.includes(p.provider) ? <>
              <Button size="sm" loading={busy === `${p.id}-approve`} onClick={() => act(p, 'approve')}>{t('approve')}</Button>
              <Button size="sm" variant="dangerGhost" loading={busy === `${p.id}-reject`} onClick={() => act(p, 'reject')}>{t('reject')}</Button></>
              : p.provider !== 'demo' && <Button size="sm" variant="secondary" loading={busy === `${p.id}-check`} onClick={() => act(p, 'check')}>{t('verify')}</Button>)}
            </Td>
          </tr>
        ))}
      </Table>
    </>
  )
}
