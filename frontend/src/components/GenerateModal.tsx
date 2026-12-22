import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../lib/api'
import { useI18n } from '../lib/i18nContext'
import { useFetch } from '../lib/useFetch'
import { money } from '../lib/format'
import { Button, Field, Input, Modal, Select, Toggle } from './ui'
import { useToast } from '../lib/toast'

export default function GenerateModal({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone?: () => void }) {
  const { t, lang } = useI18n()
  const toast = useToast()
  const nav = useNavigate()
  const { data: plans } = useFetch<any[]>(open ? '/api/plans' : null)
  const { data: routers } = useFetch<any[]>(open ? '/api/routers' : null)
  const { data: resellers } = useFetch<any[]>(open ? '/api/resellers' : null)
  const [form, setF] = useState<any>({ quantity: 20, prefix: '', code_length: 6, charset: 'digits', same_password: true, note: '', reseller_id: null })
  const [busy, setBusy] = useState(false)
  // valeurs par défaut dérivées (1er forfait actif, 1er routeur) sans effet de bord
  const f = { ...form, plan_id: form.plan_id ?? plans?.find((p) => p.is_active)?.id, router_id: form.router_id ?? routers?.[0]?.id }
  const plan = plans?.find((p) => p.id === f.plan_id)
  const submit = async () => {
    setBusy(true)
    try {
      const r = await api<any>('/api/vouchers/batches', { body: f })
      toast(`${r.batch.pushed_count}/${r.batch.quantity} ${t('generated')}${r.errors.length ? ' · ' + r.errors[0] : ''}`, r.errors.length ? 'err' : 'ok')
      onDone?.(); onClose(); nav(`/batches/${r.batch.id}/print`)
    } catch (e: any) { toast(e.message, 'err') }
    setBusy(false)
  }
  return (
    <Modal open={open} onClose={onClose} title={t('generate')}>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label={t('plan')} className="sm:col-span-2"><Select value={f.plan_id ?? ''} onChange={(e) => setF({ ...f, plan_id: Number(e.target.value) })}>
          {plans?.filter((p) => p.is_active).map((p) => <option key={p.id} value={p.id}>{p.name} · {money(p.price_htg, 'HTG', lang)}</option>)}</Select></Field>
        <Field label={t('router')}><Select value={f.router_id ?? ''} onChange={(e) => setF({ ...f, router_id: Number(e.target.value) })}>
          {routers?.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}</Select></Field>
        <Field label={t('reseller')}><Select value={f.reseller_id ?? ''} onChange={(e) => setF({ ...f, reseller_id: e.target.value ? Number(e.target.value) : null })}>
          <option value="">{t('none')}</option>{resellers?.filter((r) => r.is_active).map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}</Select></Field>
        <Field label={t('quantity')} hint="1 – 2000"><Input type="number" min={1} max={2000} value={f.quantity} onChange={(e) => setF({ ...f, quantity: Number(e.target.value) })} /></Field>
        <Field label={t('length')}><Input type="number" min={4} max={16} value={f.code_length} onChange={(e) => setF({ ...f, code_length: Number(e.target.value) })} /></Field>
        <Field label={t('charset')}><Select value={f.charset} onChange={(e) => setF({ ...f, charset: e.target.value })}>
          <option value="digits">{t('cs_digits')} (0-9)</option><option value="upper">{t('cs_upper')} (A-Z)</option><option value="alnum">{t('cs_alnum')}</option></Select></Field>
        <Field label={t('prefix')} hint="0-6"><Input maxLength={6} value={f.prefix} onChange={(e) => setF({ ...f, prefix: e.target.value.replace(/[^A-Za-z0-9]/g, '') })} /></Field>
        <Field label={t('note')} className="sm:col-span-2"><Input value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} /></Field>
        <div className="sm:col-span-2"><Toggle checked={f.same_password} onChange={(v) => setF({ ...f, same_password: v })} label={t('same_password')} /></div>
        {plan && <div className="rounded-xl bg-slate-50 p-3 text-sm sm:col-span-2 dark:bg-slate-800/60">{t('total')} : <b>{money(Number(plan.price_htg) * f.quantity, 'HTG', lang)}</b> · {money(Number(plan.price_usd) * f.quantity, 'USD', lang)}</div>}
        <div className="flex justify-end gap-2 sm:col-span-2"><Button variant="secondary" onClick={onClose}>{t('cancel')}</Button><Button loading={busy} onClick={submit}>{t('generate')}</Button></div>
      </div>
    </Modal>
  )
}
