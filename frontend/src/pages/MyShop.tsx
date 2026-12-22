import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, openPdf } from '../lib/api'
import { useI18n } from '../lib/i18nContext'
import { useFetch } from '../lib/useFetch'
import { money } from '../lib/format'
import { useToast } from '../lib/toast'
import { Badge, Button, Card, Field, Input, Modal, PageHeader, Select, Stat } from '../components/ui'
import { Icon } from '../components/icons'
import { TxTable } from '../components/ResellerTx'
import SendWhatsApp from '../components/SendWhatsApp'
import InstallApp from '../components/InstallApp'

type Me = {
  reseller: any
  permissions: { generate: boolean; sell: boolean; renew: boolean; view_sessions: boolean; max_batch: number }
  available_htg: number | null
  today: { count: number; htg: number; commission_htg: number }
  week: { count: number; htg: number; commission_htg: number }
  month: { count: number; htg: number; commission_htg: number }
  plans: { id: number; name: string; color: string; price_htg: number; price_usd: number; commission_percent: number; unit_cost_htg: number; stock: number }[]
  routers: { id: number; name: string; online: boolean }[]
}

export default function MyShop() {
  const { t, lang } = useI18n()
  const toast = useToast()
  const { data, reload } = useFetch<Me>('/api/reseller/me')
  const [routerId, setRouterId] = useState<number | null>(null)
  const [sold, setSold] = useState<any | null>(null)
  const [busy, setBusy] = useState<number | null>(null)
  const [gen, setGen] = useState<{ plan: Me['plans'][number]; quantity: number } | null>(null)
  const [txKey, setTxKey] = useState(0)
  const [ren, setRen] = useState<{ code: string; plan_id: number | null }>({ code: '', plan_id: null })
  if (!data) return null
  const r = data.reseller
  const prepaid = r.billing_mode === 'prepaid'
  const rid = routerId ?? data.routers[0]?.id

  const sell = async (planId: number) => {
    setBusy(planId)
    try {
      setSold(await api('/api/reseller/sell', { body: { plan_id: planId, router_id: rid } }))
      reload(); setTxKey((k) => k + 1)
    } catch (e: any) { toast(e.message, 'err') } finally { setBusy(null) }
  }
  const generate = async () => {
    if (!gen) return
    try {
      const res = await api<any>('/api/reseller/batches', { body: { plan_id: gen.plan.id, router_id: rid, quantity: gen.quantity } })
      setGen(null); reload(); setTxKey((k) => k + 1)
      toast(res.errors?.length ? res.errors[0] : t('saved'), res.errors?.length ? 'err' : undefined)
    } catch (e: any) { toast(e.message, 'err') }
  }

  const renew = async () => {
    const planId = ren.plan_id ?? data.plans[0]?.id
    try {
      const res = await api<any>('/api/reseller/renew', { body: { code: ren.code.trim(), plan_id: planId, router_id: rid } })
      toast(res.status === 'applied' ? `${t('renewed')} : ${res.code}` : `${t('renew_pending')} : ${res.error}`, res.status === 'applied' ? undefined : 'err')
      setRen({ code: '', plan_id: planId }); reload(); setTxKey((k) => k + 1)
    } catch (e: any) { toast(e.message, 'err') }
  }

  return (
    <>
      <InstallApp />
      <PageHeader title={r.name} subtitle={t('my_shop')}
        actions={data.routers.length > 1 && <Select value={rid} onChange={(e) => setRouterId(Number(e.target.value))}>
          {data.routers.map((x) => <option key={x.id} value={x.id}>{x.name}{x.online ? '' : ' (hors ligne)'}</option>)}</Select>} />

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {prepaid
          ? <Stat label={t('wallet')} value={money(r.wallet_htg, 'HTG', lang)} sub={Number(r.credit_limit_htg) > 0 ? `${t('available')} : ${money(data.available_htg ?? 0, 'HTG', lang)}` : undefined} icon={<Icon name="pay" className="h-5 w-5" />} />
          : <Stat label={t('balance')} value={money(r.balance_htg, 'HTG', lang)} icon={<Icon name="pay" className="h-5 w-5" />} />}
        <Stat label={t('revenue_today')} value={money(data.today.htg, 'HTG', lang)} sub={`${data.today.count} · ${t('your_commission')} ${money(data.today.commission_htg, 'HTG', lang)}`} />
        <Stat label={t('revenue_week')} value={money(data.week.htg, 'HTG', lang)} sub={`${data.week.count} · ${money(data.week.commission_htg, 'HTG', lang)}`} />
        <Stat label={t('this_month')} value={money(data.month.htg, 'HTG', lang)} sub={`${t('commission_earned')} : ${money(data.month.commission_htg, 'HTG', lang)}`} />
      </div>

      <div className="mt-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {data.plans.map((p) => (
          <Card key={p.id}>
            <div className="flex items-start justify-between gap-3">
              <div>
                <div className="flex items-center gap-2 font-semibold"><span className="h-2.5 w-2.5 rounded-full" style={{ background: p.color }} />{p.name}</div>
                <div className="mt-1 text-2xl font-bold">{money(p.price_htg, 'HTG', lang)}</div>
                <div className="text-xs text-slate-500">{t('your_cost')} {money(p.unit_cost_htg, 'HTG', lang)} · {t('your_commission')} {p.commission_percent}%</div>
              </div>
              <span className="whitespace-nowrap"><Badge color={p.stock ? 'blue' : 'gray'}>{p.stock} {t('in_stock')}</Badge></span>
            </div>
            <div className="mt-4 grid grid-cols-2 gap-2 [&>button]:whitespace-nowrap">
              {data.permissions.sell && <Button loading={busy === p.id} disabled={!rid} onClick={() => sell(p.id)}>{t('sell_now')}</Button>}
              {data.permissions.generate && <Button variant="secondary" disabled={!rid} onClick={() => setGen({ plan: p, quantity: Math.min(10, data.permissions.max_batch) })}>{t('generate')}</Button>}
            </div>
          </Card>
        ))}
      </div>

      {data.permissions.renew && <Card className="mt-6" title={t('renew_code')}>
        <div className="flex flex-wrap items-end gap-3">
          <Field label={t('code')} className="w-40"><Input className="font-mono" value={ren.code} onChange={(e) => setRen({ ...ren, code: e.target.value })} /></Field>
          <Field label={t('plan')} className="min-w-48 flex-1"><Select value={ren.plan_id ?? data.plans[0]?.id ?? ''} onChange={(e) => setRen({ ...ren, plan_id: Number(e.target.value) })}>
            {data.plans.map((p) => <option key={p.id} value={p.id}>{p.name} · {money(p.price_htg, 'HTG', lang)}</option>)}</Select></Field>
          <Button disabled={ren.code.trim().length < 3} onClick={renew}>{t('renew')}</Button>
        </div>
        <p className="mt-2 text-xs text-slate-500">{t('renew_hint')}</p>
      </Card>}

      <div className="mt-6 flex flex-wrap gap-2">
        <Link to="/vouchers"><Button variant="secondary">{t('vouchers')}</Button></Link>
        <Link to="/batches"><Button variant="secondary">{t('batches')}</Button></Link>
        {data.permissions.view_sessions && <Link to="/sessions"><Button variant="secondary">{t('sessions')}</Button></Link>}
      </div>

      <Card className="mt-6" title={t('transactions')} action={<Button size="sm" variant="secondary" onClick={() => openPdf(`/api/reseller/statement?lang=${lang}`, 'releve.pdf').catch((e) => toast(e.message, 'err'))}>{t('rp_statement')}</Button>}><TxTable key={txKey} url="/api/reseller/transactions?size=50" /></Card>

      <Modal open={!!sold} onClose={() => setSold(null)} title={t('sold_code')}>
        {sold && <div className="space-y-3 text-center">
          <div className="font-mono text-4xl font-bold tracking-widest">{sold.code}</div>
          {sold.password && sold.password !== sold.code && <div className="font-mono text-lg">{t('password')} : {sold.password}</div>}
          <p className="text-sm text-slate-500">{t('give_code')}</p>
          <SendWhatsApp voucherId={sold.id} />
          <Button onClick={() => setSold(null)}>OK</Button>
        </div>}
      </Modal>

      <Modal open={!!gen} onClose={() => setGen(null)} title={`${t('generate')} · ${gen?.plan.name ?? ''}`}>
        {gen && <div className="space-y-4">
          <Field label={`${t('quantity')} (max ${data.permissions.max_batch})`}>
            <Input type="number" min={1} max={data.permissions.max_batch} value={gen.quantity} onChange={(e) => setGen({ ...gen, quantity: Number(e.target.value) })} /></Field>
          {prepaid && <p className="text-sm">{t('total_cost')} : <b>{money(gen.plan.unit_cost_htg * gen.quantity, 'HTG', lang)}</b> · {t('available')} {money(data.available_htg ?? 0, 'HTG', lang)}</p>}
          <div className="flex justify-end gap-2"><Button variant="secondary" onClick={() => setGen(null)}>{t('cancel')}</Button><Button onClick={generate}>{t('generate')}</Button></div>
        </div>}
      </Modal>
    </>
  )
}
