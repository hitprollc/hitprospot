import { useState } from 'react'
import { Link } from 'react-router-dom'
import { getToken } from '../lib/api'
import { useI18n } from '../lib/i18nContext'
import { useFetch } from '../lib/useFetch'
import { dateTime } from '../lib/format'
import { Badge, Button, PageHeader, Table, Td } from '../components/ui'
import { Icon } from '../components/icons'
import GenerateModal from '../components/GenerateModal'
import { useAuth } from '../lib/authContext'

async function downloadCsv(id: number) {
  const r = await fetch(`/api/vouchers/batches/${id}/export.csv`, { headers: { Authorization: `Bearer ${getToken()}` } })
  const url = URL.createObjectURL(await r.blob())
  const a = document.createElement('a'); a.href = url; a.download = `hitprospot-lot-${id}.csv`; a.click(); URL.revokeObjectURL(url)
}

export default function Batches() {
  const { t, lang } = useI18n()
  const { user } = useAuth()
  const staff = user?.role !== 'reseller'
  const [gen, setGen] = useState(false)
  const { data, reload } = useFetch<any[]>('/api/vouchers/batches')
  const { data: plans } = useFetch<any[]>(staff ? '/api/plans' : null)
  const { data: routers } = useFetch<any[]>(staff ? '/api/routers' : null)
  const { data: resellers } = useFetch<any[]>(staff ? '/api/resellers' : null)
  return (
    <>
      <PageHeader title={t('batches')} actions={staff && <Button onClick={() => setGen(true)}><Icon name="plus" className="h-4 w-4" />{t('generate')}</Button>} />
      <Table head={['#', t('date'), t('plan'), t('router'), t('reseller'), t('quantity'), t('pushed'), t('note'), '']} empty={data?.length === 0}>
        {data?.map((b) => (
          <tr key={b.id}>
            <Td className="text-slate-400">{b.id}</Td>
            <Td>{dateTime(b.created_at, lang)}</Td>
            <Td>{plans?.find((p) => p.id === b.plan_id)?.name || `#${b.plan_id}`}</Td>
            <Td>{routers?.find((r) => r.id === b.router_id)?.name || `#${b.router_id}`}</Td>
            <Td>{resellers?.find((r) => r.id === b.reseller_id)?.name || '—'}</Td>
            <Td>{b.quantity}</Td>
            <Td><Badge color={b.pushed_count === b.quantity ? 'green' : 'amber'}>{b.pushed_count}/{b.quantity}</Badge></Td>
            <Td className="max-w-[200px] truncate text-slate-500">{b.note}</Td>
            <Td className="text-right">
              <Link to={`/batches/${b.id}/print`}><Button size="sm" variant="secondary"><Icon name="print" className="h-3.5 w-3.5" />{t('print')}</Button></Link>
              <Button size="sm" variant="ghost" onClick={() => downloadCsv(b.id)}>CSV</Button>
              <Link to={`/vouchers?batch_id=${b.id}`}><Button size="sm" variant="ghost">{t('vouchers')}</Button></Link>
            </Td>
          </tr>
        ))}
      </Table>
      <GenerateModal open={gen} onClose={() => setGen(false)} onDone={reload} />
    </>
  )
}
