import { useState } from 'react'
import { api, openPdf } from '../lib/api'
import { useI18n } from '../lib/i18nContext'
import { useFetch } from '../lib/useFetch'
import { money } from '../lib/format'
import { Badge, Button, Field, Input, Modal, PageHeader, Select, Table, Td, Textarea, Toggle } from '../components/ui'
import { useToast } from '../lib/toast'
import { Icon } from '../components/icons'
import { useAuth } from '../lib/authContext'
import { TxTable } from '../components/ResellerTx'

const EMPTY = {
  name: '', phone: '', zone: '', commission_percent: 10, is_active: true, notes: '', billing_mode: 'postpaid',
  credit_limit_htg: 0, plan_commissions: {}, permissions: { generate: true, sell: true, renew: false, view_sessions: false, max_batch: 100, plan_ids: [], router_ids: [] },
}

function toggleId(list: number[], id: number) {
  return list.includes(id) ? list.filter((x) => x !== id) : [...list, id]
}

export default function Resellers() {
  const { t, lang } = useI18n()
  const toast = useToast()
  const { user } = useAuth()
  const isAdmin = user?.role === 'admin'
  const { data, reload } = useFetch<any[]>('/api/resellers')
  const { data: plans } = useFetch<any[]>('/api/plans')
  const { data: routers } = useFetch<any[]>('/api/routers')
  const [form, setForm] = useState<any | null>(null)
  const [money_, setMoney] = useState<{ kind: 'settle' | 'topup' | 'adjust'; r: any; amount: any; note: string; account: string } | null>(null)
  const [hist, setHist] = useState<any | null>(null)

  const save = async () => {
    try {
      const { id, name, phone, zone, commission_percent, is_active, notes, billing_mode, credit_limit_htg, plan_commissions, permissions } = form
      const pc = Object.fromEntries(Object.entries(plan_commissions || {}).filter(([, v]) => v !== '' && v !== null))
      await api(id ? `/api/resellers/${id}` : '/api/resellers', {
        method: id ? 'PUT' : 'POST',
        body: { name, phone, zone, commission_percent, is_active, notes, billing_mode, credit_limit_htg: credit_limit_htg || 0, plan_commissions: pc, permissions },
      })
      setForm(null); reload(); toast(t('saved'))
    } catch (e: any) { toast(e.message, 'err') }
  }
  const doMoney = async () => {
    if (!money_) return
    const { kind, r, amount, note, account } = money_
    try {
      await api(`/api/resellers/${r.id}/${kind}`, { body: kind === 'adjust' ? { account, amount_htg: amount, note } : { amount_htg: amount, note } })
      setMoney(null); reload(); toast(t('saved'))
    } catch (e: any) { toast(e.message, 'err') }
  }
  const perms = form ? { ...EMPTY.permissions, ...form.permissions } : EMPTY.permissions
  const setPerm = (k: string, v: any) => setForm({ ...form, permissions: { ...perms, [k]: v } })

  return (
    <>
      <PageHeader title={t('resellers')} actions={isAdmin && <Button onClick={() => setForm({ ...EMPTY })}><Icon name="plus" className="h-4 w-4" />{t('add')}</Button>} />
      <Table head={[t('name'), t('commission'), t('stock'), t('sold'), t('account'), '']} empty={data?.length === 0}>
        {data?.map((r) => {
          const prepaid = r.billing_mode === 'prepaid'
          const value = prepaid ? Number(r.wallet_htg) : Number(r.balance_htg)
          return (
          <tr key={r.id} className={r.is_active ? '' : 'opacity-50'}>
            <Td><div className="font-medium">{r.name}</div><div className="text-xs text-slate-400">{[r.zone, r.phone].filter(Boolean).join(' · ')}{r.accounts ? ` · ${r.accounts} ${t('accounts').toLowerCase()}` : ''}</div></Td>
            <Td>{Number(r.commission_percent)}%{Object.keys(r.plan_commissions || {}).length > 0 && <span className="ml-1 text-xs text-slate-400">+{Object.keys(r.plan_commissions).length}</span>}</Td>
            <Td><Badge color="blue">{r.stock}</Badge></Td>
            <Td><div>{r.sold}</div><div className="text-xs text-slate-400">{money(r.revenue_htg, 'HTG', lang)}</div></Td>
            <Td><div className={prepaid ? (value < 0 ? 'font-semibold text-red-600' : '') : (value > 0 ? 'font-semibold text-amber-600' : '')}>{money(value, 'HTG', lang)}</div>
              <div className="text-xs text-slate-400">{t(prepaid ? 'wallet' : 'balance')}</div></Td>
            <Td className="text-right">
              <Button size="sm" variant="ghost" onClick={() => setHist(r)}>{t('history')}</Button>
              <Button size="sm" variant="ghost" onClick={() => openPdf(`/api/reports/resellers/${r.id}/statement?lang=${lang}`, `releve-${r.id}.pdf`).catch((e) => toast(e.message, 'err'))}>{t('rp_statement')}</Button>
              {isAdmin && <>
                {prepaid
                  ? <Button size="sm" variant="secondary" onClick={() => setMoney({ kind: 'topup', r, amount: '', note: '', account: 'wallet' })}>{t('topup')}</Button>
                  : <Button size="sm" variant="secondary" onClick={() => setMoney({ kind: 'settle', r, amount: Math.max(0, Number(r.balance_htg)), note: '', account: 'balance' })}>{t('settle')}</Button>}
                <Button size="sm" variant="ghost" onClick={() => setMoney({ kind: 'adjust', r, amount: '', note: '', account: prepaid ? 'wallet' : 'balance' })}>{t('adjust')}</Button>
                <Button size="sm" variant="ghost" onClick={() => setForm({ ...EMPTY, ...r, permissions: { ...EMPTY.permissions, ...r.permissions } })}>{t('edit')}</Button></>}
            </Td>
          </tr>)
        })}
      </Table>

      <Modal wide open={!!form} onClose={() => setForm(null)} title={form?.id ? t('edit') : t('add')}>
        {form && <div className="grid gap-4 sm:grid-cols-2">
          <Field label={t('name')} className="sm:col-span-2"><Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
          <Field label={t('phone')}><Input value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} /></Field>
          <Field label={t('zone')}><Input value={form.zone} onChange={(e) => setForm({ ...form, zone: e.target.value })} /></Field>
          <Field label={t('billing_mode')}><Select value={form.billing_mode} onChange={(e) => setForm({ ...form, billing_mode: e.target.value })}>
            <option value="postpaid">{t('postpaid')}</option><option value="prepaid">{t('prepaid')}</option></Select></Field>
          {form.billing_mode === 'prepaid'
            ? <Field label={t('credit_limit')}><Input type="number" min={0} value={form.credit_limit_htg} onChange={(e) => setForm({ ...form, credit_limit_htg: e.target.value })} /></Field>
            : <div />}
          <Field label={`${t('commission')} % (${t('default_value')})`}><Input type="number" min={0} max={100} value={form.commission_percent} onChange={(e) => setForm({ ...form, commission_percent: e.target.value })} /></Field>
          <div className="flex items-end"><Toggle checked={form.is_active} onChange={(v) => setForm({ ...form, is_active: v })} label={t('active')} /></div>

          {plans && plans.length > 0 && <Field label={t('plan_commissions')} className="sm:col-span-2">
            <div className="grid gap-2 sm:grid-cols-3">
              {plans.filter((p) => p.is_active).map((p) => (
                <label key={p.id} className="flex items-center gap-2 rounded-lg border border-slate-200 px-3 py-1.5 text-sm dark:border-slate-700">
                  <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: p.color }} />
                  <span className="flex-1 truncate">{p.name}</span>
                  <input type="number" min={0} max={100} placeholder={String(Number(form.commission_percent))} className="w-16 rounded border border-slate-200 bg-transparent px-1.5 py-0.5 text-right dark:border-slate-700"
                    value={form.plan_commissions?.[String(p.id)] ?? ''} onChange={(e) => setForm({ ...form, plan_commissions: { ...form.plan_commissions, [String(p.id)]: e.target.value } })} />%
                </label>))}
            </div>
          </Field>}

          <div className="space-y-3 rounded-xl border border-slate-200 p-4 sm:col-span-2 dark:border-slate-700">
            <div className="text-sm font-semibold">{t('permissions')}</div>
            <div className="grid gap-3 sm:grid-cols-3">
              <Toggle checked={perms.generate} onChange={(v) => setPerm('generate', v)} label={t('perm_generate')} />
              <Toggle checked={perms.sell} onChange={(v) => setPerm('sell', v)} label={t('perm_sell')} />
              <Toggle checked={perms.renew} onChange={(v) => setPerm('renew', v)} label={t('perm_renew')} />
              <Toggle checked={perms.view_sessions} onChange={(v) => setPerm('view_sessions', v)} label={t('perm_view_sessions')} />
            </div>
            <Field label={t('max_batch')}><Input type="number" min={1} max={2000} value={perms.max_batch} onChange={(e) => setPerm('max_batch', Number(e.target.value))} /></Field>
            <Field label={t('allowed_plans')}><div className="flex flex-wrap gap-2">
              {plans?.filter((p) => p.is_active).map((p) => (
                <button type="button" key={p.id} onClick={() => setPerm('plan_ids', toggleId(perms.plan_ids, p.id))}
                  className={`rounded-full border px-3 py-1 text-xs ${perms.plan_ids.includes(p.id) ? 'border-brand-600 bg-brand-50 text-brand-700 dark:bg-brand-500/15' : 'border-slate-200 dark:border-slate-700'}`}>{p.name}</button>))}
            </div></Field>
            <Field label={t('allowed_routers')}><div className="flex flex-wrap gap-2">
              {routers?.map((r) => (
                <button type="button" key={r.id} onClick={() => setPerm('router_ids', toggleId(perms.router_ids, r.id))}
                  className={`rounded-full border px-3 py-1 text-xs ${perms.router_ids.includes(r.id) ? 'border-brand-600 bg-brand-50 text-brand-700 dark:bg-brand-500/15' : 'border-slate-200 dark:border-slate-700'}`}>{r.name}</button>))}
            </div></Field>
          </div>
          <Field label={t('notes')} className="sm:col-span-2"><Textarea rows={2} value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} /></Field>
          <div className="flex justify-end gap-2 sm:col-span-2"><Button variant="secondary" onClick={() => setForm(null)}>{t('cancel')}</Button><Button onClick={save}>{t('save')}</Button></div>
        </div>}
      </Modal>

      <Modal open={!!money_} onClose={() => setMoney(null)} title={`${t(money_?.kind ?? 'settle')} · ${money_?.r.name ?? ''}`}>
        {money_ && <div className="space-y-4">
          {money_.kind === 'adjust' && <Field label={t('account')}><Select value={money_.account} onChange={(e) => setMoney({ ...money_, account: e.target.value })}>
            <option value="wallet">{t('wallet')}</option><option value="balance">{t('balance')}</option></Select></Field>}
          <Field label={money_.kind === 'topup' ? t('topup_amount') : money_.kind === 'settle' ? t('settle_amount') : 'HTG'} hint={money_.kind === 'adjust' ? t('adjust_hint') : undefined}>
            <Input type="number" min={money_.kind === 'adjust' ? undefined : 1} value={money_.amount} onChange={(e) => setMoney({ ...money_, amount: e.target.value })} /></Field>
          <Field label={t('note')}><Input value={money_.note} onChange={(e) => setMoney({ ...money_, note: e.target.value })} /></Field>
          <div className="flex justify-end gap-2"><Button variant="secondary" onClick={() => setMoney(null)}>{t('cancel')}</Button><Button onClick={doMoney}>{t('save')}</Button></div>
        </div>}
      </Modal>

      <Modal wide open={!!hist} onClose={() => setHist(null)} title={`${t('transactions')} · ${hist?.name ?? ''}`}>
        {hist && <TxTable url={`/api/resellers/${hist.id}/transactions?size=200`} />}
      </Modal>
    </>
  )
}
