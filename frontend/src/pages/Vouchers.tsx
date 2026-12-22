import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api, openPdf } from '../lib/api'
import { useI18n } from '../lib/i18nContext'
import { useFetch } from '../lib/useFetch'
import { bytes, dateTime, money } from '../lib/format'
import { Badge, Button, Input, Modal, PageHeader, Select, Table, Td } from '../components/ui'
import SendWhatsApp from '../components/SendWhatsApp'
import { useToast } from '../lib/toast'
import { Icon } from '../components/icons'
import GenerateModal from '../components/GenerateModal'
import RenewModal from '../components/RenewModal'
import { useAuth } from '../lib/authContext'

const STATUS_COLOR: Record<string, any> = { new: 'blue', active: 'green', expired: 'gray', disabled: 'amber', deleted: 'red' }

export default function Vouchers() {
  const { t, lang, currency } = useI18n()
  const toast = useToast()
  const { user } = useAuth()
  const staff = user?.role !== 'reseller'
  const [sp, setSp] = useSearchParams()
  const [q, setQ] = useState('')
  const [gen, setGen] = useState(false)
  const [renew, setRenew] = useState<any | null>(null)
  const [wa, setWa] = useState<any | null>(null)
  const status = sp.get('status') || ''
  const router = sp.get('router_id') || ''
  const plan = sp.get('plan_id') || ''
  const page = Number(sp.get('page') || 1)
  const qs = new URLSearchParams({ page: String(page), size: '50', ...(status && { status }), ...(router && { router_id: router }), ...(plan && { plan_id: plan }), ...(q && { q }) })
  const { data, reload } = useFetch<any>(`/api/vouchers?${qs}`, [], 30000)
  const { data: plans } = useFetch<any[]>(staff ? '/api/plans' : null)
  const { data: routers } = useFetch<any[]>(staff ? '/api/routers' : null)
  const set = (k: string, v: string) => { const n = new URLSearchParams(sp); if (v) n.set(k, v); else n.delete(k); n.delete('page'); setSp(n) }
  const act = async (id: number, a: string, method = 'POST') => {
    try { await api(`/api/vouchers/${id}${a ? '/' + a : ''}`, { method }); reload() } catch (e: any) { toast(e.message, 'err') }
  }
  const planName = (id: number) => plans?.find((p) => p.id === id)?.name || `#${id}`
  const pages = data ? Math.ceil(data.total / data.size) : 1
  return (
    <>
      <PageHeader title={t('vouchers')} subtitle={data && `${data.total}`} actions={staff && <Button onClick={() => setGen(true)}><Icon name="plus" className="h-4 w-4" />{t('generate')}</Button>} />
      <div className="mb-4 flex flex-wrap gap-2">
        <Input className="max-w-xs" placeholder={t('search')} value={q} onChange={(e) => setQ(e.target.value)} />
        <Select className="w-auto" value={status} onChange={(e) => set('status', e.target.value)}>
          <option value="">{t('status')} : {t('all')}</option>{['new', 'active', 'expired', 'disabled', 'deleted'].map((s) => <option key={s} value={s}>{t('st_' + s)}</option>)}</Select>
        {staff && <Select className="w-auto" value={plan} onChange={(e) => set('plan_id', e.target.value)}><option value="">{t('plan')} : {t('all')}</option>{plans?.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select>}
        {staff && <Select className="w-auto" value={router} onChange={(e) => set('router_id', e.target.value)}><option value="">{t('router')} : {t('all')}</option>{routers?.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}</Select>}
      </div>
      <Table head={[t('code'), t('plan'), t('status'), t('price'), t('first_login'), t('expires'), t('usage'), t('mac'), '']} empty={data?.items.length === 0}>
        {data?.items.map((v: any) => (
          <tr key={v.id} className="hover:bg-slate-50/60 dark:hover:bg-slate-800/30">
            <Td className="font-mono font-semibold tracking-wider">{v.code}{v.password !== v.code && <span className="ml-2 text-xs font-normal text-slate-400">/ {v.password}</span>}</Td>
            <Td>{planName(v.plan_id)}</Td>
            <Td><div className="flex gap-1"><Badge color={STATUS_COLOR[v.status]}>{t('st_' + v.status)}</Badge>{!v.pushed && v.status === 'new' && <Badge color="red" >{t('not_pushed')}</Badge>}</div></Td>
            <Td>{money(currency === 'USD' ? v.price_usd : v.price_htg, currency, lang)}</Td>
            <Td>{dateTime(v.first_login_at, lang)}</Td>
            <Td>{dateTime(v.expires_at, lang)}</Td>
            <Td>{v.bytes_in + v.bytes_out ? bytes(v.bytes_in + v.bytes_out) : '—'}</Td>
            <Td className="font-mono text-xs">{v.bound_mac ? <span title={t('locked_device')}>🔒 {v.bound_mac}</span> : v.last_mac || '—'}</Td>
            <Td className="text-right">
              {staff && <>
                {!v.pushed && v.status === 'new' && <Button size="sm" variant="ghost" onClick={() => act(v.id, 'push')} title={v.push_error}>{t('retry')}</Button>}
                {v.status === 'disabled' ? <Button size="sm" variant="ghost" onClick={() => act(v.id, 'enable')}>{t('enable')}</Button>
                  : ['new', 'active'].includes(v.status) && <Button size="sm" variant="ghost" onClick={() => act(v.id, 'disable')}>{t('disable')}</Button>}
                {v.status === 'new' && <Button size="sm" variant="ghost" onClick={() => act(v.id, 'sell')}>{t('mark_sold')}</Button>}
                {['new', 'active', 'expired'].includes(v.status) && <Button size="sm" variant="ghost" onClick={() => setRenew(v)}>{t('renew')}</Button>}
                {['new', 'active'].includes(v.status) && <Button size="sm" variant="ghost" onClick={() => openPdf(`/api/tickets/pdf?ids=${v.id}&fmt=80&currency=${currency}&lang=${lang}`, `ticket-${v.code}.pdf`).catch((e) => toast(e.message, 'err'))}>{t('ticket')}</Button>}
                {['new', 'active'].includes(v.status) && <Button size="sm" variant="ghost" onClick={() => setWa(v)}>WhatsApp</Button>}
                {v.bound_mac && ['active', 'new'].includes(v.status) && <Button size="sm" variant="ghost" onClick={() => confirm(t('confirm_reset_device')) && act(v.id, 'reset-device')}>{t('reset_device')}</Button>}
                {['new', 'active', 'disabled'].includes(v.status) && <Button size="sm" variant="dangerGhost" onClick={() => confirm(t('confirm_delete')) && act(v.id, '', 'DELETE')}>{t('delete')}</Button>}
              </>}
            </Td>
          </tr>
        ))}
      </Table>
      {pages > 1 && (
        <div className="mt-4 flex items-center justify-end gap-2 text-sm">
          <Button size="sm" variant="secondary" disabled={page <= 1} onClick={() => { const n = new URLSearchParams(sp); n.set('page', String(page - 1)); setSp(n) }}>{t('prev')}</Button>
          <span>{t('page')} {page} / {pages}</span>
          <Button size="sm" variant="secondary" disabled={page >= pages} onClick={() => { const n = new URLSearchParams(sp); n.set('page', String(page + 1)); setSp(n) }}>{t('next')}</Button>
        </div>
      )}
      <GenerateModal open={gen} onClose={() => setGen(false)} onDone={reload} />
      <Modal open={!!wa} onClose={() => setWa(null)} title={`WhatsApp · ${wa?.code ?? ''}`}>
        {wa && <div className="space-y-3"><p className="text-sm text-slate-500">{t('wa_send_help')}</p><SendWhatsApp voucherId={wa.id} /></div>}
      </Modal>
      <RenewModal voucher={renew} onClose={() => setRenew(null)} onDone={reload} />
    </>
  )
}
