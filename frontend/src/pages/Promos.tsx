import { useState } from 'react'
import { api } from '../lib/api'
import { useI18n } from '../lib/i18nContext'
import { useFetch } from '../lib/useFetch'
import { dateTime, money } from '../lib/format'
import { useToast } from '../lib/toast'
import { useAuth } from '../lib/authContext'
import { Icon } from '../components/icons'
import { Badge, Button, Field, Input, Modal, PageHeader, Select, Table, Td, Toggle } from '../components/ui'

const EMPTY = { code: '', kind: 'percent', percent: 10, amount_htg: 0, amount_usd: 0, plan_ids: [] as number[], renewals: true, max_uses: 0, starts_at: '', ends_at: '', is_active: true, note: '' }
const local = (iso: string | null) => (iso ? new Date(iso).toISOString().slice(0, 16) : '')

/** Codes promo saisis par les clients sur la page d'achat en ligne. */
export default function Promos() {
  const { t, lang } = useI18n()
  const toast = useToast()
  const { user } = useAuth()
  const admin = user?.role === 'admin'
  const { data, reload } = useFetch<any[]>('/api/promos')
  const { data: plans } = useFetch<any[]>('/api/plans')
  const [form, setForm] = useState<any | null>(null)
  const set = (k: string, v: any) => setForm({ ...form, [k]: v })
  const save = async () => {
    const { id, kind, starts_at, ends_at, percent, amount_htg, amount_usd, ...rest } = form
    const body = { ...rest, percent: kind === 'percent' ? Number(percent) : 0, amount_htg: kind === 'amount' ? String(amount_htg || 0) : '0', amount_usd: kind === 'amount' ? String(amount_usd || 0) : '0', starts_at: starts_at ? new Date(starts_at).toISOString() : null, ends_at: ends_at ? new Date(ends_at).toISOString() : null, max_uses: Number(rest.max_uses) }
    try { await api(id ? `/api/promos/${id}` : '/api/promos', { method: id ? 'PUT' : 'POST', body }); setForm(null); reload(); toast(t('saved')) } catch (e: any) { toast(e.message, 'err') }
  }
  const remove = async (id: number) => {
    if (!confirm(t('confirm_delete'))) return
    try { await api(`/api/promos/${id}`, { method: 'DELETE' }); reload() } catch (e: any) { toast(e.message, 'err') }
  }
  const value = (p: any) => (p.percent ? `−${p.percent} %` : [Number(p.amount_htg) > 0 && `−${money(p.amount_htg, 'HTG', lang)}`, Number(p.amount_usd) > 0 && `−${money(p.amount_usd, 'USD', lang)}`].filter(Boolean).join(' · '))
  const planNames = (ids: number[]) => (ids.length ? ids.map((i) => plans?.find((p) => p.id === i)?.name ?? `#${i}`).join(', ') : t('all'))
  return (
    <>
      <PageHeader title={t('promos')} subtitle={t('promo_sub')} actions={admin && <Button onClick={() => setForm({ ...EMPTY })}><Icon name="plus" className="h-4 w-4" />{t('add')}</Button>} />
      <Table head={[t('code'), t('promo_discount'), t('plans'), t('promo_uses'), t('promo_period'), t('promo_total'), t('status'), '']} empty={data?.length === 0}>
        {data?.map((p) => (
          <tr key={p.id} className={p.is_active ? '' : 'opacity-50'}>
            <Td className="font-mono font-semibold">{p.code}{p.note && <div className="font-sans text-xs font-normal text-slate-400">{p.note}</div>}</Td>
            <Td>{value(p)}</Td>
            <Td className="text-xs">{planNames(p.plan_ids)}{!p.renewals && <div className="text-slate-400">{t('promo_no_renewals')}</div>}</Td>
            <Td>{p.uses}{p.max_uses ? ` / ${p.max_uses}` : ''}</Td>
            <Td className="text-xs">{p.starts_at || p.ends_at ? <>{dateTime(p.starts_at, lang)}<br />→ {dateTime(p.ends_at, lang)}</> : '—'}</Td>
            <Td className="text-xs">{p.revenue_htg > 0 && <div>{money(p.revenue_htg, 'HTG', lang)} <span className="text-emerald-600">(−{money(p.discount_htg, 'HTG', lang)})</span></div>}{p.revenue_usd > 0 && <div>{money(p.revenue_usd, 'USD', lang)} <span className="text-emerald-600">(−{money(p.discount_usd, 'USD', lang)})</span></div>}{!p.revenue_htg && !p.revenue_usd && '—'}</Td>
            <Td><Badge color={p.is_active ? 'green' : 'gray'}>{p.is_active ? t('active') : t('st_disabled')}</Badge></Td>
            <Td className="text-right">{admin && <>
              <Button size="sm" variant="ghost" onClick={() => setForm({ ...p, kind: p.percent ? 'percent' : 'amount', starts_at: local(p.starts_at), ends_at: local(p.ends_at) })}>{t('edit')}</Button>
              <Button size="sm" variant="dangerGhost" onClick={() => remove(p.id)}>{t('delete')}</Button></>}</Td>
          </tr>
        ))}
      </Table>
      <Modal open={!!form} onClose={() => setForm(null)} title={form?.id ? t('edit') : t('add')}>
        {form && <div className="grid gap-4 sm:grid-cols-2">
          <Field label={t('code')}><Input className="font-mono uppercase" value={form.code} onChange={(e) => set('code', e.target.value)} placeholder="NOEL2026" /></Field>
          <Field label={t('promo_kind')}><Select value={form.kind} onChange={(e) => set('kind', e.target.value)}><option value="percent">%</option><option value="amount">{t('promo_amount')}</option></Select></Field>
          {form.kind === 'percent'
            ? <Field label="%"><Input type="number" min={1} max={100} value={form.percent} onChange={(e) => set('percent', e.target.value)} /></Field>
            : <><Field label="HTG"><Input type="number" min={0} value={form.amount_htg} onChange={(e) => set('amount_htg', e.target.value)} /></Field>
              <Field label="USD"><Input type="number" min={0} step="0.01" value={form.amount_usd} onChange={(e) => set('amount_usd', e.target.value)} /></Field></>}
          <Field label={t('promo_max_uses')} hint={t('promo_unlimited')}><Input type="number" min={0} value={form.max_uses} onChange={(e) => set('max_uses', e.target.value)} /></Field>
          <Field label={t('promo_start')}><Input type="datetime-local" value={form.starts_at} onChange={(e) => set('starts_at', e.target.value)} /></Field>
          <Field label={t('promo_end')}><Input type="datetime-local" value={form.ends_at} onChange={(e) => set('ends_at', e.target.value)} /></Field>
          <div className="sm:col-span-2">
            <div className="mb-1 text-sm font-medium">{t('plans')} <span className="text-xs font-normal text-slate-400">({t('promo_all_plans')})</span></div>
            <div className="flex flex-wrap gap-2">{plans?.filter((p) => p.is_public).map((p) => {
              const on = form.plan_ids.includes(p.id)
              return <button type="button" key={p.id} onClick={() => set('plan_ids', on ? form.plan_ids.filter((i: number) => i !== p.id) : [...form.plan_ids, p.id])}
                className={`rounded-full border px-3 py-1 text-xs ${on ? 'border-brand-600 bg-brand-50 text-brand-700 dark:bg-brand-900/30 dark:text-brand-200' : 'border-slate-200 dark:border-slate-700'}`}>{p.name}</button>
            })}</div>
          </div>
          <Field label={t('note')} className="sm:col-span-2"><Input value={form.note} onChange={(e) => set('note', e.target.value)} /></Field>
          <Toggle checked={form.renewals} onChange={(v) => set('renewals', v)} label={t('promo_renewals')} />
          <Toggle checked={form.is_active} onChange={(v) => set('is_active', v)} label={t('active')} />
          <div className="flex justify-end gap-2 sm:col-span-2"><Button variant="secondary" onClick={() => setForm(null)}>{t('cancel')}</Button><Button disabled={form.code.trim().length < 3} onClick={save}>{t('save')}</Button></div>
        </div>}
      </Modal>
    </>
  )
}
