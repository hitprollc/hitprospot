import { useState } from 'react'
import { api } from '../lib/api'
import { useI18n } from '../lib/i18nContext'
import { useFetch } from '../lib/useFetch'
import { dateTime, money } from '../lib/format'
import { useToast } from '../lib/toast'
import { Badge, Button, Field, Input, Modal, Select, Toggle } from './ui'

const REN_COLOR: Record<string, 'green' | 'amber' | 'red'> = { applied: 'green', pending: 'amber', failed: 'red' }

/** Renouvellement d'un code existant (le client garde son code). */
export default function RenewModal({ voucher, onClose, onDone }: { voucher: any | null; onClose: () => void; onDone: () => void }) {
  const { t, lang } = useI18n()
  const toast = useToast()
  const { data: plans } = useFetch<any[]>(voucher ? '/api/plans' : null)
  const { data: hist, reload } = useFetch<{ items: any[] }>(voucher ? `/api/renewals?voucher_id=${voucher.id}` : null)
  const [planId, setPlanId] = useState<number | null>(null)
  const [sale, setSale] = useState(true)
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const active = plans?.filter((p) => p.is_active) ?? []
  const pid = planId ?? voucher?.plan_id ?? active[0]?.id
  const plan = active.find((p) => p.id === pid)

  const submit = async () => {
    setBusy(true)
    try {
      const r = await api<any>(`/api/renewals/voucher/${voucher.id}`, { body: { plan_id: pid, record_sale: sale, note } })
      toast(r.status === 'applied' ? t('renewed') : `${t('renew_pending')} : ${r.error}`, r.status === 'applied' ? undefined : 'err')
      reload(); onDone(); setNote('')
    } catch (e: any) { toast(e.message, 'err') } finally { setBusy(false) }
  }
  const retry = async (id: number) => {
    try { await api(`/api/renewals/${id}/retry`, { method: 'POST' }); reload(); onDone() } catch (e: any) { toast(e.message, 'err') }
  }

  return (
    <Modal open={!!voucher} onClose={onClose} title={`${t('renew')} · ${voucher?.code ?? ''}`}>
      {voucher && <div className="space-y-4">
        <p className="text-sm text-slate-500">{t('renew_hint')}</p>
        <Field label={t('plan')}><Select value={pid ?? ''} onChange={(e) => setPlanId(Number(e.target.value))}>
          {active.map((p) => <option key={p.id} value={p.id}>{p.name} · {money(p.price_htg, 'HTG', lang)}</option>)}</Select></Field>
        <Toggle checked={sale} onChange={setSale} label={sale ? `${t('record_sale')} (${plan ? money(plan.price_htg, 'HTG', lang) : ''})` : t('free_renewal')} />
        <Field label={t('note')}><Input value={note} onChange={(e) => setNote(e.target.value)} /></Field>
        <div className="flex justify-end gap-2"><Button variant="secondary" onClick={onClose}>{t('cancel')}</Button><Button loading={busy} disabled={!pid} onClick={submit}>{t('renew')}</Button></div>
        {hist && hist.items.length > 0 && <div className="border-t border-slate-100 pt-3 dark:border-slate-800">
          <div className="mb-2 text-sm font-semibold">{t('history')}</div>
          <div className="space-y-2">{hist.items.map((r) => (
            <div key={r.id} className="flex items-center justify-between gap-2 text-sm">
              <div><div>{r.plan_name} · {money(r.amount_htg, 'HTG', lang)} <span className="text-xs text-slate-400">({r.channel})</span></div>
                <div className="text-xs text-slate-400">{dateTime(r.created_at, lang)}{r.new_expires_at ? ` → ${dateTime(r.new_expires_at, lang)}` : ''}{r.error ? ` · ${r.error}` : ''}</div></div>
              <div className="flex items-center gap-1"><Badge color={REN_COLOR[r.status] ?? 'gray'}>{t('ren_' + r.status)}</Badge>
                {r.status !== 'applied' && <Button size="sm" variant="ghost" onClick={() => retry(r.id)}>{t('retry')}</Button>}</div>
            </div>))}</div>
        </div>}
      </div>}
    </Modal>
  )
}
