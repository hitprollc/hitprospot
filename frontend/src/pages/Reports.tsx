import { useState } from 'react'
import { api, downloadBinary } from '../lib/api'
import { useI18n } from '../lib/i18nContext'
import { useFetch } from '../lib/useFetch'
import { money } from '../lib/format'
import { useToast } from '../lib/toast'
import { useAuth } from '../lib/authContext'
import { MiniChart } from '../components/MiniChart'
import { Button, Card, Field, Input, PageHeader, Select, Stat, Table, Td } from '../components/ui'

const ymd = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
const today = () => ymd(new Date())
const firstOfMonth = () => { const d = new Date(); return ymd(new Date(d.getFullYear(), d.getMonth(), 1)) }
const REVENUE = '#4f46e5'

/** Rapports comptables : recettes, commissions, dépenses, bénéfice ; exports Excel / PDF. */
export default function Reports() {
  const { t, lang } = useI18n()
  const toast = useToast()
  const { user } = useAuth()
  const admin = user?.role === 'admin'
  const [range, setRange] = useState({ from: firstOfMonth(), to: today(), router: '' })
  const qs = new URLSearchParams({ date_from: range.from, date_to: range.to, ...(range.router && { router_id: range.router }) })
  const { data: r, reload } = useFetch<any>(`/api/reports/summary?${qs}`, [qs.toString()])
  const { data: exp, reload: reloadExp } = useFetch<any>(`/api/reports/expenses?date_from=${range.from}&date_to=${range.to}`, [range.from, range.to])
  const { data: routers } = useFetch<any[]>('/api/routers')
  const [form, setForm] = useState({ spent_on: today(), category: 'starlink', description: '', amount_htg: '', amount_usd: '', router_id: '' })
  const exportAs = (fmt: string) => downloadBinary(`/api/reports/export?${qs}&fmt=${fmt}&lang=${lang}`, `hitprospot-rapport-${range.from}-${range.to}.${fmt}`).catch((e) => toast(e.message, 'err'))
  const addExpense = async () => {
    try {
      await api('/api/reports/expenses', { body: { ...form, amount_htg: form.amount_htg || '0', amount_usd: form.amount_usd || '0', router_id: form.router_id ? Number(form.router_id) : null } })
      setForm({ ...form, description: '', amount_htg: '', amount_usd: '' }); reload(); reloadExp(); toast(t('saved'))
    } catch (e: any) { toast(e.message, 'err') }
  }
  const delExpense = async (id: number) => {
    if (!confirm(t('confirm_delete'))) return
    try { await api(`/api/reports/expenses/${id}`, { method: 'DELETE' }); reload(); reloadExp() } catch (e: any) { toast(e.message, 'err') }
  }
  const both = (h: number, u: number) => <>{money(h, 'HTG', lang)}{u ? <div className="text-xs text-slate-500">{money(u, 'USD', lang)}</div> : null}</>
  const group = (key: string, title: string) => r && r[key].length > 0 && (
    <Card title={title}>
      <Table head={[t('name'), t('rp_count'), t('rp_revenue'), t('commission')]}>
        {r[key].map((g: any) => <tr key={String(g.key)}><Td>{g.key === null && key === 'by_reseller' ? t('rp_direct') : g.name}</Td><Td>{g.count}</Td><Td>{both(g.htg, g.usd)}</Td><Td>{g.commission_htg ? money(g.commission_htg, 'HTG', lang) : '—'}</Td></tr>)}
      </Table>
    </Card>)
  return (
    <>
      <PageHeader title={t('reports')} subtitle={t('rp_sub')} actions={<div className="flex gap-2">
        <Button variant="secondary" onClick={() => exportAs('xlsx')}>Excel</Button>
        <Button variant="secondary" onClick={() => exportAs('pdf')}>PDF</Button></div>} />
      <div className="mb-5 flex flex-wrap items-end gap-3">
        <Field label={t('promo_start')}><Input type="date" value={range.from} onChange={(e) => setRange({ ...range, from: e.target.value })} /></Field>
        <Field label={t('promo_end')}><Input type="date" value={range.to} onChange={(e) => setRange({ ...range, to: e.target.value })} /></Field>
        <Field label={t('router')}><Select value={range.router} onChange={(e) => setRange({ ...range, router: e.target.value })}><option value="">{t('all')}</option>{routers?.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</Select></Field>
      </div>
      {r && <>
        <div className="mb-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Stat label={t('rp_revenue')} value={both(r.sales.htg, r.sales.usd)} sub={`${r.sales.count} ${t('sold')}`} />
          <Stat label={t('rp_commissions')} value={money(r.commissions_htg, 'HTG', lang)} sub={r.discounts.htg || r.discounts.usd ? `${t('rp_discounts')} : ${money(r.discounts.htg, 'HTG', lang)}${r.discounts.usd ? ' · ' + money(r.discounts.usd, 'USD', lang) : ''}` : undefined} />
          <Stat label={t('rp_expenses')} value={both(r.expenses.htg, r.expenses.usd)} />
          <Stat label={t('rp_profit')} value={<span className={r.net.total_htg < 0 ? 'text-rose-600' : ''}>{money(r.net.total_htg, 'HTG', lang)}</span>} sub={`${money(r.net.htg, 'HTG', lang)} · ${money(r.net.usd, 'USD', lang)} · 1 USD = ${r.usd_to_htg} HTG`} />
        </div>
        <Card className="mb-6" title={t('rp_daily')}>
          <MiniChart times={r.daily.map((d: any) => `${d.date}T12:00:00`)} format={(v) => money(v, 'HTG', lang)}
            series={[{ key: 'htg', label: 'HTG', color: REVENUE, values: r.daily.map((d: any) => d.htg) }]} />
        </Card>
        <div className="grid gap-6 lg:grid-cols-2">
          {group('by_plan', t('rp_by_plan'))}
          {group('by_reseller', t('rp_by_reseller'))}
          {group('by_router', t('rp_by_router'))}
          {group('by_channel', t('rp_by_channel'))}
        </div>
      </>}
      <Card className="mt-6" title={t('rp_expenses')}>
        {admin && <div className="mb-4 grid gap-3 sm:grid-cols-3 lg:grid-cols-7">
          <Field label={t('date')}><Input type="date" value={form.spent_on} onChange={(e) => setForm({ ...form, spent_on: e.target.value })} /></Field>
          <Field label={t('rp_category')}><Input list="hps-exp-cat" value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })} /></Field>
          <Field label={t('description')} className="lg:col-span-2"><Input value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} /></Field>
          <Field label="HTG"><Input type="number" min={0} value={form.amount_htg} onChange={(e) => setForm({ ...form, amount_htg: e.target.value })} /></Field>
          <Field label="USD"><Input type="number" min={0} step="0.01" value={form.amount_usd} onChange={(e) => setForm({ ...form, amount_usd: e.target.value })} /></Field>
          <div className="flex items-end"><Button className="w-full" disabled={!form.amount_htg && !form.amount_usd} onClick={addExpense}>{t('add')}</Button></div>
          <datalist id="hps-exp-cat">{exp?.categories.map((c: string) => <option key={c} value={c} />)}</datalist>
        </div>}
        <Table head={[t('date'), t('rp_category'), t('description'), t('router'), 'HTG', 'USD', '']} empty={exp?.items.length === 0}>
          {exp?.items.map((x: any) => <tr key={x.id}><Td>{x.spent_on}</Td><Td>{x.category}</Td><Td>{x.description}</Td><Td>{routers?.find((y) => y.id === x.router_id)?.name ?? '—'}</Td>
            <Td>{Number(x.amount_htg) ? money(x.amount_htg, 'HTG', lang) : '—'}</Td><Td>{Number(x.amount_usd) ? money(x.amount_usd, 'USD', lang) : '—'}</Td>
            <Td className="text-right">{admin && <Button size="sm" variant="dangerGhost" onClick={() => delExpense(x.id)}>{t('delete')}</Button>}</Td></tr>)}
        </Table>
      </Card>
    </>
  )
}
