import { useState } from 'react'
import { api } from '../lib/api'
import { useI18n } from '../lib/i18nContext'
import { useFetch } from '../lib/useFetch'
import { money } from '../lib/format'
import { Badge, Button, Field, Input, Modal, PageHeader, Table, Td, Textarea, Toggle } from '../components/ui'
import { useToast } from '../lib/toast'
import { Icon } from '../components/icons'
import { useAuth } from '../lib/authContext'

export default function Resellers() {
  const { t, lang } = useI18n()
  const toast = useToast()
  const { user } = useAuth()
  const isAdmin = user?.role === 'admin'
  const { data, reload } = useFetch<any[]>('/api/resellers')
  const [form, setForm] = useState<any | null>(null)
  const [settle, setSettle] = useState<any | null>(null)
  const save = async () => {
    try {
      const { id, name, phone, zone, commission_percent, is_active, notes } = form
      await api(id ? `/api/resellers/${id}` : '/api/resellers', { method: id ? 'PUT' : 'POST', body: { name, phone, zone, commission_percent, is_active, notes } })
      setForm(null); reload(); toast(t('saved'))
    } catch (e: any) { toast(e.message, 'err') }
  }
  const doSettle = async () => {
    try { await api(`/api/resellers/${settle.id}/settle`, { body: { amount_htg: settle.amount, note: settle.note || '' } }); setSettle(null); reload(); toast(t('saved')) } catch (e: any) { toast(e.message, 'err') }
  }
  return (
    <>
      <PageHeader title={t('resellers')} actions={isAdmin && <Button onClick={() => setForm({ name: '', phone: '', zone: '', commission_percent: 10, is_active: true, notes: '' })}><Icon name="plus" className="h-4 w-4" />{t('add')}</Button>} />
      <Table head={[t('name'), t('phone'), t('zone'), t('commission'), t('stock'), t('sold'), t('amount'), t('balance'), '']} empty={data?.length === 0}>
        {data?.map((r) => (
          <tr key={r.id} className={r.is_active ? '' : 'opacity-50'}>
            <Td className="font-medium">{r.name}</Td><Td>{r.phone}</Td><Td>{r.zone}</Td><Td>{Number(r.commission_percent)}%</Td>
            <Td><Badge color="blue">{r.stock}</Badge></Td><Td>{r.sold}</Td><Td>{money(r.revenue_htg, 'HTG', lang)}</Td>
            <Td className={Number(r.balance_htg) > 0 ? 'font-semibold text-amber-600' : ''}>{money(r.balance_htg, 'HTG', lang)}</Td>
            <Td className="text-right">{isAdmin && <>
              <Button size="sm" variant="secondary" onClick={() => setSettle({ ...r, amount: Math.max(0, Number(r.balance_htg)) })}>{t('settle')}</Button>
              <Button size="sm" variant="ghost" onClick={() => setForm({ ...r })}>{t('edit')}</Button></>}
            </Td>
          </tr>
        ))}
      </Table>
      <Modal open={!!form} onClose={() => setForm(null)} title={form?.id ? t('edit') : t('add')}>
        {form && <div className="grid gap-4 sm:grid-cols-2">
          <Field label={t('name')} className="sm:col-span-2"><Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
          <Field label={t('phone')}><Input value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} /></Field>
          <Field label={t('zone')}><Input value={form.zone} onChange={(e) => setForm({ ...form, zone: e.target.value })} /></Field>
          <Field label={`${t('commission')} %`}><Input type="number" min={0} max={100} value={form.commission_percent} onChange={(e) => setForm({ ...form, commission_percent: e.target.value })} /></Field>
          <div className="flex items-end"><Toggle checked={form.is_active} onChange={(v) => setForm({ ...form, is_active: v })} label={t('active')} /></div>
          <Field label={t('notes')} className="sm:col-span-2"><Textarea rows={2} value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} /></Field>
          <div className="flex justify-end gap-2 sm:col-span-2"><Button variant="secondary" onClick={() => setForm(null)}>{t('cancel')}</Button><Button onClick={save}>{t('save')}</Button></div>
        </div>}
      </Modal>
      <Modal open={!!settle} onClose={() => setSettle(null)} title={`${t('settle')} · ${settle?.name}`}>
        {settle && <div className="space-y-4">
          <Field label={t('settle_amount')}><Input type="number" min={1} value={settle.amount} onChange={(e) => setSettle({ ...settle, amount: e.target.value })} /></Field>
          <Field label={t('note')}><Input value={settle.note || ''} onChange={(e) => setSettle({ ...settle, note: e.target.value })} /></Field>
          <div className="flex justify-end gap-2"><Button variant="secondary" onClick={() => setSettle(null)}>{t('cancel')}</Button><Button onClick={doSettle}>{t('save')}</Button></div>
        </div>}
      </Modal>
    </>
  )
}
