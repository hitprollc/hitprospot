import { useState } from 'react'
import { useI18n } from '../lib/i18nContext'
import { useFetch } from '../lib/useFetch'
import { dateTime, money } from '../lib/format'
import { Badge, Button, Input, PageHeader, Select, Stat, Table, Td } from '../components/ui'
import { useAuth } from '../lib/authContext'

export default function Sales() {
  const { t, lang, currency } = useI18n()
  const { user } = useAuth()
  const staff = user?.role !== 'reseller'
  const [f, setF] = useState({ channel: '', router_id: '', reseller_id: '', date_from: '', date_to: '' })
  const [page, setPage] = useState(1)
  const qs = new URLSearchParams({ page: String(page), size: '50' })
  Object.entries(f).forEach(([k, v]) => v && qs.set(k, k.startsWith('date') ? new Date(v + 'T00:00').toISOString() : v))
  const { data } = useFetch<any>(`/api/sales?${qs}`)
  const { data: plans } = useFetch<any[]>(staff ? '/api/plans' : null)
  const { data: routers } = useFetch<any[]>(staff ? '/api/routers' : null)
  const { data: resellers } = useFetch<any[]>(staff ? '/api/resellers' : null)
  const up = (k: string, v: string) => { setF({ ...f, [k]: v }); setPage(1) }
  return (
    <>
      <PageHeader title={t('sales')} />
      <div className="mb-4 grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Stat label={t('total')} value={data?.total ?? '—'} />
        <Stat label="HTG" value={money(data?.sum_htg || 0, 'HTG', lang)} />
        <Stat label="USD" value={money(data?.sum_usd || 0, 'USD', lang)} />
        <Stat label={t('commission')} value={money(data?.sum_commission_htg || 0, 'HTG', lang)} />
      </div>
      <div className="mb-4 flex flex-wrap gap-2">
        <Input type="date" className="w-auto" value={f.date_from} onChange={(e) => up('date_from', e.target.value)} />
        <Input type="date" className="w-auto" value={f.date_to} onChange={(e) => up('date_to', e.target.value)} />
        <Select className="w-auto" value={f.channel} onChange={(e) => up('channel', e.target.value)}><option value="">{t('channel')} : {t('all')}</option>{['cash', 'reseller', 'moncash', 'natcash', 'demo'].map((c) => <option key={c}>{c}</option>)}</Select>
        {staff && <Select className="w-auto" value={f.router_id} onChange={(e) => up('router_id', e.target.value)}><option value="">{t('router')} : {t('all')}</option>{routers?.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}</Select>}
        {staff && <Select className="w-auto" value={f.reseller_id} onChange={(e) => up('reseller_id', e.target.value)}><option value="">{t('reseller')} : {t('all')}</option>{resellers?.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}</Select>}
      </div>
      <Table head={[t('date'), t('plan'), t('channel'), t('router'), t('reseller'), t('amount'), t('commission')]} empty={data?.items.length === 0}>
        {data?.items.map((s: any) => (
          <tr key={s.id}>
            <Td>{dateTime(s.created_at, lang)}</Td><Td>{plans?.find((p) => p.id === s.plan_id)?.name || '—'}</Td>
            <Td><Badge color={s.channel === 'moncash' || s.channel === 'natcash' ? 'green' : s.channel === 'reseller' ? 'blue' : 'gray'}>{s.channel}</Badge></Td>
            <Td>{routers?.find((r) => r.id === s.router_id)?.name || '—'}</Td><Td>{resellers?.find((r) => r.id === s.reseller_id)?.name || '—'}</Td>
            <Td className="font-medium">{money(currency === 'USD' ? s.amount_usd : s.amount_htg, currency, lang)}</Td>
            <Td>{Number(s.commission_htg) ? money(s.commission_htg, 'HTG', lang) : '—'}</Td>
          </tr>
        ))}
      </Table>
      {data && data.total > data.size && <div className="mt-4 flex justify-end gap-2">
        <Button size="sm" variant="secondary" disabled={page <= 1} onClick={() => setPage(page - 1)}>{t('prev')}</Button>
        <Button size="sm" variant="secondary" disabled={page * data.size >= data.total} onClick={() => setPage(page + 1)}>{t('next')}</Button></div>}
    </>
  )
}
