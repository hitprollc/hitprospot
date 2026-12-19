import { useEffect, useState } from 'react'
import { api } from '../lib/api'
import { useI18n } from '../lib/i18n'
import { useFetch } from '../lib/useFetch'
import { Button, Card, Field, Input, PageHeader, Select, Textarea, Toggle, useToast } from '../components/ui'

export const PROVIDER_LABEL: Record<string, string> = { moncash: 'MonCash', natcash: 'NatCash', stripe: 'Stripe (carte)', paypal: 'PayPal', cashapp: 'Cash App', zelle: 'Zelle', demo: 'Démo (test)' }

export default function Portal() {
  const { t } = useI18n()
  const toast = useToast()
  const { data: settings, reload } = useFetch<any>('/api/settings')
  const { data: routers } = useFetch<any[]>('/api/routers')
  const [p, setP] = useState<any>(null)
  const [page, setPage] = useState('login.html')
  const [rid, setRid] = useState<number | null>(null)
  const [stamp, setStamp] = useState(0)
  useEffect(() => { if (settings) setP(settings.portal) }, [settings])
  useEffect(() => { if (routers?.length && !rid) setRid(routers[0].id) }, [routers, rid])
  if (!p) return null
  const save = async () => {
    try {
      await api('/api/settings/portal', { method: 'PUT', body: p })
      await api('/api/settings/payments', { method: 'PUT', body: settings.payments })
      toast(t('saved')); reload(); setStamp(Date.now())
    } catch (e: any) { toast(e.message, 'err') }
  }
  const pay = settings.payments
  const setPay = (k: string, v: boolean) => { settings.payments = { ...pay, [k]: v }; setP({ ...p }) }
  return (
    <>
      <PageHeader title={t('portal')} actions={<Button onClick={save}>{t('save')}</Button>} />
      <div className="grid gap-6 lg:grid-cols-2">
        <div className="space-y-6">
          <Card title={t('portal')}>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label={t('title')} className="sm:col-span-2"><Input value={p.title} onChange={(e) => setP({ ...p, title: e.target.value })} /></Field>
              <Field label={t('logo_url')} className="sm:col-span-2"><Input value={p.logo_url} placeholder="https://…/logo.png" onChange={(e) => setP({ ...p, logo_url: e.target.value })} /></Field>
              <Field label={t('primary_color')}><Input type="color" className="h-10 p-1" value={p.primary_color} onChange={(e) => setP({ ...p, primary_color: e.target.value })} /></Field>
              <Field label={t('accent_color')}><Input type="color" className="h-10 p-1" value={p.accent_color} onChange={(e) => setP({ ...p, accent_color: e.target.value })} /></Field>
              <Field label={t('default_language')}><Select value={p.default_language} onChange={(e) => setP({ ...p, default_language: e.target.value })}><option value="fr">Français</option><option value="ht">Kreyòl</option><option value="en">English</option></Select></Field>
              <Field label={t('support_phone')}><Input value={p.support_phone} onChange={(e) => setP({ ...p, support_phone: e.target.value })} /></Field>
              {(['fr', 'ht', 'en'] as const).map((l) => (
                <Field key={l} label={`${t('welcome_text')} (${l.toUpperCase()})`} className="sm:col-span-2"><Textarea rows={2} value={p.welcome[l]} onChange={(e) => setP({ ...p, welcome: { ...p.welcome, [l]: e.target.value } })} /></Field>
              ))}
              <div className="space-y-3 sm:col-span-2">
                <Toggle checked={p.show_plans} onChange={(v) => setP({ ...p, show_plans: v })} label={t('show_plans')} />
                <Toggle checked={p.same_password} onChange={(v) => setP({ ...p, same_password: v })} label={t('same_password')} />
                <Toggle checked={p.online_payment} onChange={(v) => setP({ ...p, online_payment: v })} label={t('online_payment')} />
              </div>
            </div>
          </Card>
          <Card title={t('providers')}>
            <div className="space-y-3">
              {Object.entries(settings.system.providers).filter(([n]) => n !== 'demo' || settings.system.demo_mode).map(([n, ok]: any) => (
                <div key={n} className="flex items-center justify-between">
                  <Toggle checked={!!pay[`${n}_enabled`]} onChange={(v) => setPay(`${n}_enabled`, v)} label={PROVIDER_LABEL[n] || n} />
                  <span className={ok ? 'text-xs text-emerald-600' : 'text-xs text-slate-400'}>{ok ? t('configured') : t('not_configured')}</span>
                </div>
              ))}
            </div>
          </Card>
        </div>
        <Card title={t('preview')} action={<div className="flex gap-2">
          <Select className="w-auto py-1 text-xs" value={rid ?? ''} onChange={(e) => setRid(Number(e.target.value))}>{routers?.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}</Select>
          <Select className="w-auto py-1 text-xs" value={page} onChange={(e) => setPage(e.target.value)}>{['login.html', 'alogin.html', 'status.html', 'logout.html'].map((x) => <option key={x}>{x}</option>)}</Select></div>}>
          {rid && <iframe key={`${rid}-${page}-${stamp}`} title="preview" src={`/portal/${rid}/preview/${page}`} className="h-[680px] w-full rounded-xl border border-slate-200 dark:border-slate-700" />}
          <p className="mt-3 text-xs text-slate-500">{t('push_portal')} : {t('routers')} → {t('push_portal')}</p>
        </Card>
      </div>
    </>
  )
}
