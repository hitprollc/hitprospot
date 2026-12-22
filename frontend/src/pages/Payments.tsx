import { useState } from 'react'
import { api } from '../lib/api'
import { useI18n } from '../lib/i18nContext'
import { useFetch } from '../lib/useFetch'
import { dateTime } from '../lib/format'
import { Badge, Button, Card, Modal, PageHeader, Select, Table, Td } from '../components/ui'
import { useToast } from '../lib/toast'
import { PROVIDER_LABEL } from '../lib/constants'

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
  const { data: rec, reload: reloadRec } = useFetch<any>('/api/payments/reconciliation', [data])
  const [events, setEvents] = useState<any | null>(null)
  const anomalies = rec ? rec.paid_without_voucher.length + rec.voucher_not_on_router.length + (rec.renewals_pending?.length ?? 0) + rec.stale_pending.length + rec.recent_errors.length : 0
  const reconcile = async () => {
    setBusy('reconcile')
    try { const r = await api<any>('/api/payments/reconcile', { method: 'POST' }); toast(`${r.recovered} / ${r.pushed}`); reload(); reloadRec() } catch (e: any) { toast(e.message, 'err') }
    setBusy(null)
  }
  const showEvents = async (p: any) => {
    try { setEvents({ order: p.order_id, items: await api<any[]>(`/api/payments/${p.id}/events`) }) } catch (e: any) { toast(e.message, 'err') }
  }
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
              <div className="flex flex-wrap justify-end gap-1">{settings.system.providers_operational?.[n] === false ? <Badge color="red">{t('not_operational')}</Badge> : <Badge color={ok ? 'green' : 'gray'}>{ok ? t('configured') : t('src_none')}</Badge>}{settings.payments[`${n}_enabled`] && <Badge color="blue">{t('enabled')}</Badge>}</div>
            </div>
          ))}
        </div>
      </Card>}
      {rec && <Card title={t('reconciliation')} className="mb-6" action={<Button size="sm" variant="secondary" loading={busy === 'reconcile'} onClick={reconcile}>{t('reconcile')}</Button>}>
        {anomalies === 0 ? <div className="text-sm text-emerald-600">✓ {t('rec_ok')}</div> : (
          <div className="grid gap-3 text-sm sm:grid-cols-2 lg:grid-cols-5">
            {(['paid_without_voucher', 'voucher_not_on_router', 'renewals_pending', 'stale_pending', 'recent_errors'] as const).map((k) => (
              <div key={k} className="rounded-xl border border-slate-100 p-3 dark:border-slate-800">
                <div className="text-xs text-slate-500">{t('rec_' + k)}</div>
                <div className={rec[k].length ? 'text-lg font-semibold text-amber-600' : 'text-lg font-semibold'}>{rec[k].length}</div>
                {rec[k].slice(0, 3).map((x: any, i: number) => <div key={i} className="truncate font-mono text-[11px] text-slate-400">{x.order_id || x.event || (x.voucher_id && `#${x.voucher_id}`)} {x.code || x.detail?.error || x.error || ''}</div>)}
              </div>
            ))}
          </div>)}
      </Card>}
      <Table head={[t('date'), t('order'), t('provider'), t('amount'), t('payer'), t('status'), 'Réf.', '']} empty={data?.items.length === 0}>
        {data?.items.map((p: any) => (
          <tr key={p.id} className={p.status === 'pending' && MANUAL.includes(p.provider) ? 'bg-amber-50/50 dark:bg-amber-500/5' : ''}>
            <Td>{dateTime(p.created_at, lang)}</Td><Td className="font-mono text-xs">{p.order_id}</Td><Td>{PROVIDER_LABEL[p.provider] || p.provider}</Td>
            <Td className="font-medium">{Number(p.amount).toLocaleString(undefined, { minimumFractionDigits: p.currency === 'USD' ? 2 : 0 })} {p.currency}{Number(p.discount) > 0 && <div className="text-xs font-normal text-emerald-600">−{Number(p.discount).toLocaleString()} promo</div>}</Td>
            <Td><div>{p.payer_name || p.payer_phone || '—'}</div>{p.payer_name && p.payer_phone && <div className="text-xs text-slate-400">{p.payer_phone}</div>}</Td>
            <Td><Badge color={SC[p.status]}>{t('ps_' + p.status)}</Badge></Td>
            <Td className="font-mono text-xs">{p.confirmation || p.provider_reference || '—'}</Td>
            <Td className="text-right"><Button size="sm" variant="ghost" onClick={() => showEvents(p)}>{t('history')}</Button>{p.status === 'pending' && (MANUAL.includes(p.provider) ? <>
              <Button size="sm" loading={busy === `${p.id}-approve`} onClick={() => act(p, 'approve')}>{t('approve')}</Button>
              <Button size="sm" variant="dangerGhost" loading={busy === `${p.id}-reject`} onClick={() => act(p, 'reject')}>{t('reject')}</Button></>
              : p.provider !== 'demo' && <Button size="sm" variant="secondary" loading={busy === `${p.id}-check`} onClick={() => act(p, 'check')}>{t('verify')}</Button>)}
            </Td>
          </tr>
        ))}
      </Table>
      <Modal open={!!events} onClose={() => setEvents(null)} title={`${t('history')} · ${events?.order}`}>
        <div className="space-y-2 text-sm">
          {events?.items.map((e: any, i: number) => (
            <div key={i} className="flex gap-3 border-b border-slate-100 pb-2 dark:border-slate-800">
              <span className="w-32 shrink-0 text-xs text-slate-400">{dateTime(e.created_at, lang)}</span>
              <span className="font-medium">{e.event}</span>
              <span className="min-w-0 break-all font-mono text-[11px] text-slate-500">{Object.entries(e.detail || {}).map(([k, v]) => `${k}=${v}`).join(' ')}</span>
            </div>
          ))}
        </div>
      </Modal>
    </>
  )
}
